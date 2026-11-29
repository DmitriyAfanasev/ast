"""Dishka composition root. Every HTTP request owns one transaction/session."""

from collections.abc import AsyncIterator

from dishka import AsyncContainer, Provider, Scope, make_async_container, provide, provide_all
from dishka.integrations.fastapi import FastapiProvider
from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.domain.actors import Actor
from app.domain.enums import UserRole
from app.domain.errors import InvalidInput
from app.domain.ports import SearchPublisher
from app.llm.messages import SellerMessageService
from app.pricing.engine import PricingEngine
from app.repositories.catalog import CatalogRepository
from app.repositories.requests import RequestRepository
from app.repositories.searches import SearchRepository
from app.repositories.users import UserRepository
from app.services.access import AccessService, AuthenticationService
from app.services.catalog import CatalogService
from app.services.proposals import ProposalExporter
from app.services.requests import RequestService
from app.services.searches import SearchService
from app.services.users import UserService
from app.tasks.publisher import CelerySearchPublisher


class ApplicationProvider(Provider):
    scope = Scope.REQUEST

    def __init__(self, settings: Settings, sessions: async_sessionmaker[AsyncSession]) -> None:
        super().__init__()
        self.settings = settings
        self.sessions = sessions

    @provide(scope=Scope.APP)
    def get_settings(self) -> Settings:
        return self.settings

    @provide(scope=Scope.APP)
    def create_pricing_engine(self) -> PricingEngine:
        return PricingEngine()

    @provide(scope=Scope.APP)
    def create_search_publisher(self) -> SearchPublisher:
        return CelerySearchPublisher()

    @provide(scope=Scope.APP)
    def create_message_service(self, settings: Settings) -> SellerMessageService:
        return SellerMessageService(settings)

    @provide
    async def open_session(self) -> AsyncIterator[AsyncSession]:
        async with self.sessions() as session:
            try:
                yield session
            finally:
                # Read-only and failed operations must also release transaction locks.
                await session.rollback()

    @provide
    async def authenticate_actor(self, request: Request, service: AuthenticationService) -> Actor:
        raw_telegram_id = request.headers.get("x-telegram-id", "0")
        try:
            telegram_id = int(raw_telegram_id)
        except ValueError as error:
            raise InvalidInput("X-Telegram-ID должен быть целым числом") from error
        user = await service.authenticate(request.headers.get("x-api-key", ""), telegram_id)
        return Actor(id=user.id, role=UserRole(user.role), department=user.department)

    services = provide_all(
        UserRepository,
        RequestRepository,
        SearchRepository,
        CatalogRepository,
        AuthenticationService,
        AccessService,
        UserService,
        RequestService,
        SearchService,
        CatalogService,
        ProposalExporter,
    )


def create_container(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    *overrides: Provider,
) -> AsyncContainer:
    return make_async_container(
        ApplicationProvider(settings, sessions),
        FastapiProvider(),
        *overrides,
    )

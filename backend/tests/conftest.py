from collections import defaultdict

import httpx
import pytest_asyncio
from app.core.config import get_settings
from app.core.container import create_container
from app.main import create_app
from app.repositories.models import Base, User
from dishka import Provider, Scope, provide
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


@pytest_asyncio.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    @event.listens_for(engine.sync_engine, "connect")
    def foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            yield session
    finally:
        await engine.dispose()


class FakeRedis:
    def __init__(self):
        self.counts = defaultdict(int)

    async def incr(self, key):
        self.counts[key] += 1
        return self.counts[key]

    async def expire(self, key, seconds):
        return True

    async def ping(self):
        return True

    async def aclose(self):
        pass


@pytest_asyncio.fixture
async def api_application(session):
    settings = get_settings().model_copy(
        update={
            "api_key": "test-api-secret-with-at-least-24-chars",
            "enabled_providers": "fixture",
        }
    )

    class TestSessionProvider(Provider):
        @provide(scope=Scope.REQUEST, override=True)
        async def get_test_session(self) -> AsyncSession:
            return session

    factory = async_sessionmaker(session.bind, expire_on_commit=False)
    container = create_container(settings, factory, TestSessionProvider())
    application = create_app(settings, container=container, sessions=factory)
    application.state.redis = FakeRedis()
    session.add_all(
        [
            User(telegram_id=101, name="Admin", role="admin", department="AST"),
            User(telegram_id=102, name="Manager", role="manager", department="AST"),
            User(telegram_id=103, name="Other", role="manager", department="Other"),
        ]
    )
    await session.commit()
    try:
        yield application
    finally:
        await container.close()


@pytest_asyncio.fixture
async def client(api_application):
    settings = api_application.state.settings
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api_application),
        base_url="http://test",
        headers={"X-API-Key": settings.api_key, "X-Telegram-ID": "102"},
    ) as client:
        yield client

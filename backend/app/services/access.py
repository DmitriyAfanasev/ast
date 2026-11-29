"""Authentication and request access rules shared by all application scenarios."""

import secrets

from app.core.config import Settings
from app.domain.actors import Actor
from app.domain.enums import UserRole
from app.domain.errors import AccessDenied, AuthenticationFailed, EntityNotFound
from app.repositories.models import ClientRequest, User
from app.repositories.requests import RequestRepository
from app.repositories.users import UserRepository


class AuthenticationService:
    def __init__(self, repository: UserRepository, settings: Settings) -> None:
        self.repository = repository
        self.settings = settings

    async def authenticate(self, api_key: str, telegram_id: int) -> User:
        if not self.settings.api_key or not secrets.compare_digest(api_key, self.settings.api_key):
            raise AuthenticationFailed("Неверный API-ключ")
        user = await self.repository.find_by_telegram_id(telegram_id)
        if user is None or not user.active:
            raise AccessDenied("Сотрудник не авторизован или заблокирован")
        return user


class AccessService:
    def __init__(self, repository: RequestRepository) -> None:
        self.repository = repository

    async def get_accessible_request(
        self,
        request_id: str,
        actor: Actor,
        *,
        lock: bool = False,
    ) -> ClientRequest:
        request = await self.repository.get_request(request_id, lock=lock)
        if request is None:
            raise EntityNotFound("Заявка не найдена")
        if (
            actor.role == UserRole.ADMIN
            or request.assigned_user_id == actor.id
            or (actor.role == UserRole.SUPERVISOR and request.department == actor.department)
        ):
            return request
        raise AccessDenied("Нет доступа к заявке")

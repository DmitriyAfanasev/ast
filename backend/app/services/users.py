"""Employee management, including explicit administrator delegation."""

from typing import Any

from sqlalchemy.exc import IntegrityError

from app.domain.actors import Actor
from app.domain.commands import UserInput, UserUpdate
from app.domain.enums import UserRole
from app.domain.errors import AccessDenied, EntityNotFound, StateConflict
from app.repositories.models import User
from app.repositories.users import UserRepository
from app.services.audit import record_audit
from app.services.serialization import serialize_entity


class UserService:
    def __init__(self, repository: UserRepository) -> None:
        self.repository = repository

    async def get_profile(self, actor: Actor) -> dict[str, Any]:
        user = await self.repository.get_user(actor.id)
        if user is None:
            raise EntityNotFound("Сотрудник не найден")
        return serialize_entity(user)

    async def list_users(self, actor: Actor) -> list[dict[str, Any]]:
        if actor.role not in {UserRole.ADMIN, UserRole.SUPERVISOR}:
            raise AccessDenied("Недостаточно прав")
        department = actor.department if actor.role == UserRole.SUPERVISOR else None
        return [serialize_entity(user) for user in await self.repository.list_users(department)]

    async def create_user(self, body: UserInput, actor: Actor) -> dict[str, Any]:
        require_admin(actor)
        if await self.repository.find_by_telegram_id(body.telegram_id):
            raise StateConflict("Telegram ID уже зарегистрирован")
        session = self.repository.session
        user = User(**body.model_dump())
        session.add(user)
        try:
            await session.flush()
            record_audit(session, actor, "user.created", user.id)
            await session.commit()
        except IntegrityError as error:
            await session.rollback()
            raise StateConflict("Telegram ID уже зарегистрирован") from error
        return serialize_entity(user)

    async def update_user(self, user_id: str, body: UserUpdate, actor: Actor) -> dict[str, Any]:
        require_admin(actor)
        target = await self.repository.get_user(user_id)
        if target is None:
            raise EntityNotFound("Сотрудник не найден")
        if target.id == actor.id and (
            body.active is False or body.role not in (None, UserRole.ADMIN)
        ):
            raise StateConflict("Нельзя заблокировать или понизить собственную учетную запись")
        for key, value in body.model_dump(exclude_none=True).items():
            setattr(target, key, value)
        session = self.repository.session
        record_audit(session, actor, "user.updated", target.id)
        await session.commit()
        return serialize_entity(target)


def require_admin(actor: Actor) -> None:
    if actor.role != UserRole.ADMIN:
        raise AccessDenied("Только администратор может управлять доступами")

"""Persistence operations for employees and their access credentials."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.models import User


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_user(self, user_id: str) -> User | None:
        return await self.session.get(User, user_id)

    async def find_by_telegram_id(self, telegram_id: int) -> User | None:
        return await self.session.scalar(select(User).where(User.telegram_id == telegram_id))

    async def list_users(self, department: str | None = None) -> list[User]:
        query = select(User).order_by(User.created_at, User.id)
        if department is not None:
            query = query.where(User.department == department)
        return list(await self.session.scalars(query))

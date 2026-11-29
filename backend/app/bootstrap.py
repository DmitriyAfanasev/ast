import asyncio

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import create_database_engine, create_session_factory
from app.domain.enums import UserRole
from app.repositories.models import User


async def bootstrap_admin() -> None:
    settings = get_settings()
    if not settings.api_key or len(settings.api_key) < 24:
        raise RuntimeError("Укажите API_KEY длиной не менее 24 символов")
    engine = create_database_engine(settings)
    sessions = create_session_factory(engine)
    if settings.bootstrap_admin_telegram_id:
        async with sessions() as session:
            existing = await session.scalar(
                select(User).where(User.telegram_id == settings.bootstrap_admin_telegram_id)
            )
            if existing is None:
                session.add(
                    User(
                        telegram_id=settings.bootstrap_admin_telegram_id,
                        name="Администратор AST",
                        role=UserRole.ADMIN,
                        department="AST",
                    )
                )
                await session.commit()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(bootstrap_admin())

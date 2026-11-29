"""Readiness probes are infrastructure checks, never business API queries."""

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


async def check_readiness(sessions: async_sessionmaker[AsyncSession], redis: Redis) -> bool:
    try:
        async with sessions() as session:
            await session.execute(text("SELECT 1"))
        await redis.ping()
    except (SQLAlchemyError, RedisError, OSError):
        return False
    return True

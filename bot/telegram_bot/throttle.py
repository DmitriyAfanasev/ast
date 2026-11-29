"""One shared Redis budget for private messages and callback queries."""

import asyncio
import hashlib
import logging
from collections.abc import Awaitable, Callable
from typing import Any, cast

from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, Message, TelegramObject, Update
from redis.asyncio import Redis
from redis.exceptions import RedisError

log = logging.getLogger(__name__)

# The increment and initial expiry must be atomic across workers/restarts.
INCREMENT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return count
"""


class RedisThrottle(BaseMiddleware):
    def __init__(self, redis: Redis, limit: int = 45, window: int = 60) -> None:
        self.redis = redis
        self.limit = limit
        self.window = window

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if not isinstance(event, Update):
            return await handler(event, data)
        query = event.callback_query
        message = query.message if query else event.message
        if not isinstance(message, Message) or message.chat.type != "private":
            return await handler(event, data)
        user = query.from_user if query else message.from_user if message is not None else None
        if user is None:
            return None
        digest = hashlib.sha256(str(user.id).encode()).hexdigest()
        key = f"ast:bot:{data['bot'].id}:throttle:{digest}"
        try:
            async with asyncio.timeout(3):
                count = int(
                    await cast(Awaitable[str], self.redis.eval(INCREMENT, 1, key, str(self.window)))
                )
        except (RedisError, OSError, ValueError, TypeError):
            # Never log user IDs, Redis URLs or exception messages with credentials.
            log.warning("Bot throttle storage unavailable; update blocked")
            await self.notify(
                message, query, "Сервис временно недоступен. Попробуйте немного позже."
            )
            return None
        if count > self.limit:
            await self.notify(
                message,
                query,
                f"Слишком много действий. Лимит — {self.limit} в минуту. Повторите через минуту.",
            )
            return None
        return await handler(event, data)

    @staticmethod
    async def notify(message: Message, query: CallbackQuery | None, text: str) -> None:
        try:
            if query:
                await query.answer(text, show_alert=True)
            else:
                await message.answer(text)
        except TelegramAPIError:
            log.warning("Could not notify throttled user")

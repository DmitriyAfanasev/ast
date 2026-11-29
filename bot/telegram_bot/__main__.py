import asyncio
import logging

from aiogram import Bot
from aiogram.fsm.storage.base import DefaultKeyBuilder
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.types import BotCommand

from .api import Backend, Settings
from .auth import create_dispatcher
from .handlers import router
from .polling import SearchPoller
from .throttle import RedisThrottle
from .workflows import show_listings


async def run() -> None:
    settings = Settings.from_env()
    bot = Bot(settings.bot_token)
    storage = RedisStorage.from_url(
        settings.redis_url, key_builder=DefaultKeyBuilder(with_bot_id=True)
    )
    api = Backend(settings)
    poller = SearchPoller(api, bot)
    # Register at update level to cover BOTH messages and callbacks before /me or FSM.
    # Keep Redis throttling in runtime wiring; in-memory unit fixtures do not need Redis.
    dp = create_dispatcher(
        storage=storage,
        events_isolation=storage.create_isolation(),
        before_auth=(RedisThrottle(storage.redis),),
    )
    dp.include_router(router)

    async def results(user: int, chat: int, rid: str) -> None:
        state = dp.fsm.get_context(bot=bot, chat_id=chat, user_id=user)
        # Reuse the same per-user Redis isolation as incoming updates.
        async with dp.fsm.events_isolation.lock(key=state.key):
            message = await bot.send_message(chat, "Результаты подбора:")
            await show_listings(message, state, api, user, rid)

    poller.on_results = results
    try:
        await storage.redis.ping()
        await bot.set_my_commands(
            [
                BotCommand(command=name, description=description)
                for name, description in (
                    ("menu", "Главное меню"),
                    ("new", "Найти авто"),
                    ("history", "История заявок"),
                    ("rates", "Курсы валют ЦБ РФ"),
                    ("me", "Мой профиль"),
                    ("users", "Сотрудники"),
                    ("cancel", "Отмена ввода"),
                    ("help", "Помощь"),
                )
            ]
        )
        await dp.start_polling(
            bot,
            api=api,
            poller=poller,
            allowed_updates=dp.resolve_used_update_types(),
            close_bot_session=False,
        )
    finally:
        await poller.close()
        await api.close()
        await storage.close()
        await bot.session.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # Avoid logging HTTP headers, backend bodies, Telegram tokens or user message text.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(run())


if __name__ == "__main__":
    main()

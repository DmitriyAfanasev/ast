"""Actual bot authentication and commands against the application's v1 API."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock

import httpx
import pytest
from aiogram import Bot
from aiogram.filters import Command
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import Chat, Message, Update, User
from telegram_bot.api import Backend, Settings
from telegram_bot.auth import create_dispatcher
from telegram_bot.handlers import begin_new_request, history_command, staff_command, start


@pytest.mark.parametrize("command", ["menu", "help", "users", "history", "new", "start"])
async def test_commands_pass_authentication_against_actual_v1_backend(api_application, command):
    settings = Settings(
        bot_token="123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi",
        api_key=api_application.state.settings.api_key,
        backend_url="http://test",
        redis_url="redis://localhost/0",
    )
    api = Backend(settings, httpx.ASGITransport(app=api_application))
    telegram_transport = AsyncMock(return_value=True)
    bot = Bot(settings.bot_token, session=telegram_transport)
    dispatcher = create_dispatcher(storage=MemoryStorage())
    dispatcher.message.register(start, Command("menu", "help", "start"))
    dispatcher.message.register(staff_command, Command("users"))
    dispatcher.message.register(history_command, Command("history"))
    dispatcher.message.register(begin_new_request, Command("new"))
    message = Message(
        message_id=1,
        date=datetime.now(UTC),
        chat=Chat(id=101, type="private"),
        from_user=User(id=101, is_bot=False, first_name="Admin"),
        text=f"/{command}",
    )
    try:
        await dispatcher.feed_update(bot, Update(update_id=1, message=message), api=api)
        notifications = [call.args[1].text for call in telegram_transport.await_args_list]
        assert notifications
        assert all("Объект не найден" not in text for text in notifications)
        assert not any("Нет доступа" in text for text in notifications)
    finally:
        await dispatcher.fsm.close()
        await api.close()
        await bot.session.close()

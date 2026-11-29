import hashlib
from unittest.mock import AsyncMock

import pytest
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Update
from redis.exceptions import ConnectionError

from telegram_bot.auth import create_dispatcher
from telegram_bot.throttle import RedisThrottle


def update(harness, *, callback=False, update_id=1):
    bot, _, _, message, _, _ = harness
    if callback:
        query = CallbackQuery(
            id=str(update_id),
            from_user=message.from_user,
            chat_instance="chat",
            message=message,
            data="button",
        ).as_(bot)
        return Update(update_id=update_id, callback_query=query)
    return Update(update_id=update_id, message=message)


async def test_combined_message_callback_budget_and_hashed_key(harness):
    bot, session, _, _, _, _ = harness
    redis = AsyncMock()
    redis.eval.side_effect = range(1, 48)
    throttle = RedisThrottle(redis)
    handler = AsyncMock()
    for number in range(1, 48):
        await throttle(
            handler,
            update(harness, callback=number % 2 == 0, update_id=number),
            {"bot": bot},
        )
    assert handler.await_count == 45
    keys = {call.args[2] for call in redis.eval.await_args_list}
    assert keys == {f"ast:bot:{bot.id}:throttle:{hashlib.sha256(b'42').hexdigest()}"}
    assert all(call.args[1] == 1 and call.args[3] == "60" for call in redis.eval.await_args_list)
    assert session.calls[-2].__api_method__ == "answerCallbackQuery"
    assert session.calls[-2].show_alert is True
    assert "45" in session.calls[-1].text


@pytest.mark.parametrize("callback", [False, True])
async def test_redis_failure_notifies_and_never_enters_auth_or_fsm(harness, callback):
    bot, session, _, _, _, _ = harness
    redis = AsyncMock()
    redis.eval.side_effect = ConnectionError("sensitive-redis-url")
    handler = AsyncMock()
    await RedisThrottle(redis)(handler, update(harness, callback=callback), {"bot": bot})
    handler.assert_not_awaited()
    notification = session.calls[-1]
    assert "временно недоступен" in notification.text
    assert "sensitive" not in notification.text
    if callback:
        assert notification.show_alert is True


async def test_counter_does_not_mix_users(harness):
    bot, _, _, message, _, _ = harness
    redis = AsyncMock()
    redis.eval.return_value = 1
    throttle = RedisThrottle(redis)
    handler = AsyncMock()
    await throttle(handler, update(harness), {"bot": bot})
    other = message.model_copy(
        update={"from_user": message.from_user.model_copy(update={"id": 99})}
    ).as_(bot)
    await throttle(handler, Update(update_id=2, message=other), {"bot": bot})
    assert len({call.args[2] for call in redis.eval.await_args_list}) == 2


async def test_runtime_throttle_precedes_auth_and_state_loading(harness):
    bot, session, _, _, _, _ = harness
    redis = AsyncMock()
    redis.eval.side_effect = ConnectionError("unavailable")
    storage = MemoryStorage()
    storage.get_state = AsyncMock(wraps=storage.get_state)
    api = AsyncMock()
    dispatcher = create_dispatcher(storage=storage, before_auth=(RedisThrottle(redis),))
    await dispatcher.feed_update(bot, update(harness), api=api)
    api.call.assert_not_awaited()
    storage.get_state.assert_not_awaited()
    assert "временно недоступен" in session.calls[-1].text
    await dispatcher.fsm.close()

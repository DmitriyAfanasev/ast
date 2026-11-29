from aiogram.types import CallbackQuery


async def click(harness, name, **matches):
    from telegram_bot.handlers import handle_callback

    bot, session, state, message, api, poller = harness
    actions = (await state.get_data())["actions"]
    token = next(
        token
        for token, payload in reversed(list(actions.items()))
        if payload["a"] == name and all(payload.get(key) == value for key, value in matches.items())
    )
    query = CallbackQuery(
        id="query", from_user=message.from_user, chat_instance="chat", data=token, message=message
    ).as_(bot)
    await handle_callback(query, state, api, poller)
    return token


def typed(message, text):
    return message.model_copy(update={"text": text}).as_(message.bot)


def texts(session):
    return [method.text for method in session.calls if getattr(method, "text", None)]

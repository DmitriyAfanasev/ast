"""Authorize updates before Redis state loading and all form transitions."""

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware, Dispatcher
from aiogram.types import Message, TelegramObject, Update

from .api import APIError


class Authentication(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if not isinstance(event, Update):
            return await handler(event, data)
        message = event.message
        query = event.callback_query
        target = query.message if query else message
        if not isinstance(target, Message) or target.chat.type != "private":
            return None
        user = query.from_user if query else message.from_user if message is not None else None
        if user is None:
            return None
        try:
            me = await data["api"].call(user.id, "GET", "me")
            if not isinstance(me, dict) or me.get("active") is False:
                raise APIError("Нет доступа. Обратитесь к администратору.")
        except APIError as exc:
            if query:
                await query.answer(str(exc), show_alert=True)
            else:
                await target.answer(str(exc))
            return None
        data["authenticated_user"] = me
        return await handler(event, data)


def create_dispatcher(*, before_auth: tuple[BaseMiddleware, ...] = (), **kwargs: Any) -> Dispatcher:
    # Delay the built-in FSM registration, then attach it after authentication.
    # UserContextMiddleware still runs first; FSM shutdown/Redis isolation stay intact.
    dispatcher = Dispatcher(disable_fsm=True, **kwargs)
    for middleware in before_auth:
        dispatcher.update.outer_middleware(middleware)
    dispatcher.update.outer_middleware(Authentication())
    dispatcher.update.outer_middleware(dispatcher.fsm)
    return dispatcher

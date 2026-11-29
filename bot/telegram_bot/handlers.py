from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    Message,
    TelegramObject,
)

from .actions import CALLBACK_HANDLERS, CallbackContext
from .api import APIError, Backend, get_sender_id, identifier, path
from .contracts import FormValidationError, UserRole
from .forms import (
    parse_field,
)
from .polling import SearchPoller
from .rates import show_rates
from .states import Input
from .views import (
    send_listing_card,
)
from .workflows import (
    advance_form,
    ask_field,
    begin_form,
    build_action,
    build_keyboard,
    get_form_fields,
    show_history,
    show_home,
    show_profile,
    show_staff,
)

router = Router()
log = logging.getLogger(__name__)


class Errors(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        try:
            return await handler(event, data)
        except APIError as exc:
            target = event.message if isinstance(event, CallbackQuery) else event
            if isinstance(target, Message):
                await target.answer(str(exc))
        except Exception:
            log.exception("Bot handler failed")
            target = event.message if isinstance(event, CallbackQuery) else event
            if isinstance(target, Message):
                await target.answer(
                    "Не удалось выполнить действие. Проверьте историю перед повторной отправкой. "
                    "/cancel — выйти."
                )


router.message.outer_middleware(Errors())
router.callback_query.outer_middleware(Errors())
router.message.filter(F.chat.type == "private")
router.callback_query.filter(F.message.chat.type == "private")


@router.message(CommandStart())
@router.message(Command("help"))
@router.message(Command("menu"))
async def start(message: Message, state: FSMContext) -> None:
    await state.set_state(None)
    await show_home(message, state)


@router.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext) -> None:
    await state.set_state(None)
    await message.answer("Ввод отменён. Сохранённые заявки доступны в истории.")
    await show_home(message, state)


@router.message(Command("new"))
async def begin_new_request(message: Message, state: FSMContext) -> None:
    await begin_form(message, state)


@router.message(Command("rates"))
async def rates_command(message: Message) -> None:
    await show_rates(message)


@router.message(Input.form, Command("skip"))
async def skip_command(message: Message, state: FSMContext) -> None:
    await advance_form(message, state, None, skip=True)


@router.message(Input.form, F.text)
async def handle_form_input(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    key = get_form_fields(data)[data["field_index"]][0]
    try:
        value = parse_field(key, message.text or "")
    except ValueError as exc:
        await message.answer(str(exc))
        return
    await advance_form(message, state, value)


@router.message(Command("history"))
async def history_command(message: Message, state: FSMContext, api: Backend) -> None:
    await state.set_state(None)
    await show_history(message, state, api, get_sender_id(message), 1)


@router.message(Command("me"))
async def me_command(message: Message, state: FSMContext, api: Backend) -> None:
    await show_profile(message, state, api, get_sender_id(message))


@router.callback_query()
async def handle_callback(
    query: CallbackQuery, state: FSMContext, api: Backend, poller: SearchPoller
) -> None:
    await query.answer()
    if not isinstance(query.message, Message):
        return
    data = await state.get_data()
    payload = data.get("actions", {}).get(query.data)
    if not payload:
        await query.message.answer("Кнопка устарела. Откройте /history или /menu.")
        return
    message, user = query.message, query.from_user.id
    name, rid = payload["a"], payload.get("r")
    if name == "noop":
        return
    if name in {
        "save",
        "edit_field",
        "advanced",
        "review",
        "skip",
        "country",
        "country_done",
    } and payload.get("d") != data.get("draft_id"):
        await message.answer("Этот черновик уже закрыт. Откройте /new или /history.")
        return
    if name in {"skip", "country", "country_done"}:
        if await state.get_state() != Input.form.state or payload.get("i") != data.get(
            "field_index"
        ):
            await message.answer("Этот шаг уже завершён.")
            return
        field = get_form_fields(data)[data["field_index"]][0]
        if name.startswith("country") and field != "countries":
            await message.answer("Этот шаг уже завершён.")
            return
        if name == "country":
            selected = data["form_values"].get("countries", [])
            country = payload["country"]
            selected = (
                [code for code in selected if code != country]
                if country in selected
                else selected + [country]
            )
            values = data["form_values"]
            values["countries"] = selected
            await state.update_data(form_values=values)
            await ask_field(message, state)
        elif name == "country_done":
            await advance_form(message, state, data["form_values"].get("countries", []))
        else:
            await advance_form(message, state, None, skip=True)
        return
    await state.set_state(None)
    handler = CALLBACK_HANDLERS.get(name)
    if handler is None:
        raise APIError("Неизвестное действие. Откройте /menu.")
    await handler(
        CallbackContext(
            query=query,
            message=message,
            state=state,
            api=api,
            poller=poller,
            telegram_id=user,
            request_id=rid or "",
            action_name=name,
            action=payload,
            form_data=data,
        )
    )


@router.message(Command("users"))
async def staff_command(message: Message, state: FSMContext, api: Backend) -> None:
    await state.set_state(None)
    await show_staff(message, state, api, get_sender_id(message), 1)


@router.message(Input.user, F.text)
async def handle_user_input(message: Message, state: FSMContext, api: Backend) -> None:
    data = await state.get_data()
    fields = ("telegram_id", "name", "role", "department", "active")
    target = data.get("user_target")
    field = data["user_field"] if target else fields[data["user_step"]]
    text = (message.text or "").strip()
    try:
        value: str | int | bool
        if field == "telegram_id":
            value = int(text)
            if value <= 0:
                raise FormValidationError("Нужен положительный Telegram ID.")
        elif field == "role":
            if text not in set(UserRole):
                raise FormValidationError("Роль: manager, supervisor или admin.")
            value = text
        elif field == "active":
            if text.lower() not in {"да", "нет", "true", "false"}:
                raise FormValidationError("Введите да или нет.")
            value = text.lower() in {"да", "true"}
        else:
            if not text or len(text) > (200 if field == "name" else 100):
                raise FormValidationError("Неверная длина значения.")
            value = text
    except ValueError as exc:
        await message.answer(str(exc))
        return
    if target:
        await api.call(get_sender_id(message), "PATCH", path("users", target), json={field: value})
    else:
        values = data["user_values"]
        values[field] = value
        index = data["user_step"] + 1
        await state.update_data(user_values=values)
        if index < len(fields):
            await state.update_data(user_step=index)
            await message.answer(
                (
                    "",
                    "Имя сотрудника:",
                    "Роль: manager, supervisor, admin",
                    "Отдел:",
                    "Активен? да / нет",
                )[index]
            )
            return
        await api.call(get_sender_id(message), "POST", "users", json=values)
    await state.set_state(None)
    await message.answer("Данные сотрудника сохранены.")
    await show_staff(message, state, api, get_sender_id(message), 1)


@router.message(Input.url, F.text)
async def import_url(message: Message, state: FSMContext, api: Backend) -> None:
    try:
        url = parse_field("source_url", message.text or "")
    except ValueError as exc:
        await message.answer(str(exc))
        return
    data = await state.get_data()
    rid = data.get("import_request")
    endpoint = path("requests", rid, "import") if rid else "import"
    result = await api.call(get_sender_id(message), "POST", endpoint, json={"url": url})
    rid = rid or result["request_id"]
    await state.set_state(None)
    await send_listing_card(
        message,
        result,
        await build_keyboard(
            state,
            [
                [
                    (
                        "Рассчитать",
                        build_action("calculate", r=rid, l=identifier(result), mode="detailed"),
                    )
                ],
                [("К заявке", build_action("request", r=rid))],
            ],
        ),
    )


@router.message()
async def handle_fallback(message: Message) -> None:
    await message.answer(
        "Пришлите текст для текущего шага или откройте /menu. /cancel — отмена ввода."
    )

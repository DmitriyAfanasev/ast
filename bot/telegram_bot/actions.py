"""One handler per callback action; routing and stale-form checks stay at the edge."""

from __future__ import annotations

import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InputMediaPhoto,
    Message,
)

from .api import APIError, Backend, identifier, path
from .contracts import LANGUAGES, STATUSES, JsonObject, UserRole
from .forms import (
    BASIC_FILTERS,
    FILTERS,
    REQUIRED_MANUAL,
    normalize_filters,
    validate_ranges,
)
from .polling import SearchPoller
from .rates import show_rates
from .states import Input
from .views import (
    extract_photo_urls,
    format_calculation,
    format_listing_details,
    send_listing_card,
    show,
)
from .workflows import (
    ask_field,
    begin_form,
    build_action,
    build_keyboard,
    consume_action,
    get_profile,
    review_form,
    send_pdf,
    show_artifacts,
    show_history,
    show_home,
    show_listings,
    show_profile,
    show_request,
    show_staff,
)


@dataclass
class CallbackContext:
    """Validated Telegram context and server-stored action payload for one click."""

    query: CallbackQuery
    message: Message
    state: FSMContext
    api: Backend
    poller: SearchPoller
    telegram_id: int
    request_id: str
    action_name: str
    action: JsonObject
    form_data: JsonObject


async def handle_menu_action(context: CallbackContext) -> None:
    await show_home(context.message, context.state)


async def handle_new_action(context: CallbackContext) -> None:
    await begin_form(context.message, context.state)


async def handle_choose_action(context: CallbackContext) -> None:
    if context.action.get("purpose") == "import":
        await handle_import_action(context)
    else:
        await show_history(
            context.message,
            context.state,
            context.api,
            context.telegram_id,
            context.action["page"],
            context.action.get("purpose"),
        )


async def handle_select_request_action(context: CallbackContext) -> None:
    if context.action["purpose"] == "import":
        await handle_import_action(context)
    else:
        await show_listings(
            context.message,
            context.state,
            context.api,
            context.telegram_id,
            context.request_id,
        )


async def handle_request_action(context: CallbackContext) -> None:
    await show_request(
        context.message, context.state, context.api, context.telegram_id, context.request_id
    )


async def handle_edit_request_action(context: CallbackContext) -> None:
    current = await context.api.call(
        context.telegram_id, "GET", path("requests", context.request_id)
    )
    await context.state.update_data(
        form_kind="filters",
        form_values=normalize_filters(current.get("filters", {})),
        form_request=context.request_id,
        edit_one=True,
        draft_id=secrets.token_hex(6),
    )
    await review_form(context.message, context.state)


async def handle_advanced_action(context: CallbackContext) -> None:
    rows = [
        [(label, build_action("edit_field", i=index, d=context.form_data["draft_id"]))]
        for index, (key, label, _) in enumerate(FILTERS)
        if key not in {field[0] for field in BASIC_FILTERS}
    ]
    rows.append([("Назад к проверке", build_action("review", d=context.form_data["draft_id"]))])
    await context.message.answer(
        "Дополнительные фильтры", reply_markup=await build_keyboard(context.state, rows)
    )


async def handle_review_action(context: CallbackContext) -> None:
    await review_form(context.message, context.state)


async def handle_edit_field_action(context: CallbackContext) -> None:
    await context.state.update_data(field_index=context.action["i"], edit_one=True)
    await context.state.set_state(Input.form)
    await ask_field(context.message, context.state)


async def handle_save_action(context: CallbackContext) -> None:
    values = context.form_data.get("form_values", {})
    try:
        validate_ranges(values)
    except ValueError as exc:
        await context.message.answer(str(exc))
        await review_form(context.message, context.state)
        return
    existing = context.form_data.get("form_request")
    if context.form_data["form_kind"] == "manual":
        missing = REQUIRED_MANUAL - values.keys()
        if missing:
            await context.message.answer("Заполните обязательные поля автомобиля.")
            await review_form(context.message, context.state)
            return
        listing = {"source": "manual", "external_id": secrets.token_hex(12), **values}
        result = await context.api.call(
            context.telegram_id,
            "POST",
            path("requests", existing, "manual"),
            json={"listing": listing},
        )
        await consume_action(context.state, context.query.data)
        await context.state.update_data(draft_id=None)
        await send_listing_card(
            context.message,
            result,
            await build_keyboard(
                context.state, [[("К заявке", build_action("request", r=existing))]]
            ),
        )
    else:
        result = await context.api.call(
            context.telegram_id,
            "PATCH" if existing else "POST",
            path("requests", existing) if existing else "requests",
            json={"filters": values},
        )
        await consume_action(context.state, context.query.data)
        await context.state.update_data(draft_id=None)
        context.request_id = existing or identifier(result)
        await context.message.answer(
            "Изменения сохранены." if existing else "Заявка создана. Запускаю поиск…"
        )
        if not existing:
            await context.api.call(
                context.telegram_id, "POST", path("requests", context.request_id, "search")
            )
            context.poller.start(context.telegram_id, context.message.chat.id, context.request_id)
        await show_request(
            context.message, context.state, context.api, context.telegram_id, context.request_id
        )


async def handle_retry_action(context: CallbackContext) -> None:
    result = await context.api.call(
        context.telegram_id, "POST", path("requests", context.request_id, context.action_name)
    )
    if context.action_name == "retry" and result.get("retried") == 0:
        await context.message.answer("Нет сбоев источников для повтора.")
    else:
        context.poller.start(context.telegram_id, context.message.chat.id, context.request_id)
        await context.message.answer(
            "Поиск запущен. При завершении покажу автомобили. /history доступна в любой момент."
        )


async def handle_monitor_action(context: CallbackContext) -> None:
    started = context.poller.start(context.telegram_id, context.message.chat.id, context.request_id)
    await context.message.answer("Слежу за поиском." if started else "Уже слежу за этой заявкой.")


async def handle_listings_action(context: CallbackContext) -> None:
    await show_listings(
        context.message,
        context.state,
        context.api,
        context.telegram_id,
        context.request_id,
        context.action["page"],
        context.action["sort"],
        source=context.action.get("source"),
        edit=context.action.get("edit", False),
        panel=context.action.get("panel"),
    )


async def handle_details_action(context: CallbackContext) -> None:
    options: dict[str, Any] = (
        {"params": {"refresh": "true"}}
        if context.action_name == "details" or context.action.get("offset", 0) == 0
        else {}
    )
    row = await context.api.call(
        context.telegram_id,
        "GET",
        path("requests", context.request_id, "listings", context.action["l"]),
        **options,
    )
    if context.action_name == "details":
        await show(
            context.message,
            format_listing_details(row),
            await build_keyboard(
                context.state,
                [
                    [
                        (
                            "Все фото",
                            build_action(
                                "photos", r=context.request_id, l=context.action["l"], offset=0
                            ),
                        )
                    ],
                    [("К заявке", build_action("request", r=context.request_id))],
                ],
            ),
        )
    else:
        photos = extract_photo_urls(row)
        offset = context.action.get("offset", 0)
        batch = photos[offset : offset + 10]
        if len(batch) == 1:
            await context.message.answer_photo(batch[0])
        elif batch:
            await context.message.answer_media_group([InputMediaPhoto(media=url) for url in batch])
        rows = []
        if offset + len(batch) < len(photos):
            rows.append(
                [
                    (
                        "Следующие фото",
                        build_action(
                            "photos",
                            r=context.request_id,
                            l=context.action["l"],
                            offset=offset + len(batch),
                        ),
                    )
                ]
            )
        await context.message.answer(
            f"Фото {offset + 1}–{offset + len(batch)} из {len(photos)}"
            if batch
            else "Фотографий пока нет.",
            reply_markup=await build_keyboard(context.state, rows),
        )


async def handle_calculate_action(context: CallbackContext) -> None:
    result = await context.api.call(
        context.telegram_id,
        "POST",
        path("requests", context.request_id, "listings", context.action["l"], "calculate"),
        json={"mode": context.action["mode"]},
    )
    await show(
        context.message,
        format_calculation(result),
        await build_keyboard(
            context.state,
            [
                [
                    (
                        "Сформировать КП",
                        build_action("proposal", r=context.request_id, c=identifier(result)),
                    )
                ],
                [("К заявке", build_action("request", r=context.request_id))],
            ],
        ),
    )


async def handle_calc_action(context: CallbackContext) -> None:
    details = await context.api.call(
        context.telegram_id, "GET", path("requests", context.request_id)
    )
    calc = next(
        (
            row
            for row in details.get("calculations", [])
            if str(row.get("id")) == context.action["c"]
        ),
        None,
    )
    if not calc:
        raise APIError("Расчёт больше не доступен.")
    await show(
        context.message,
        format_calculation(calc),
        await build_keyboard(
            context.state,
            [
                [
                    (
                        "Сформировать КП",
                        build_action("proposal", r=context.request_id, c=context.action["c"]),
                    )
                ]
            ],
        ),
    )


async def handle_proposal_action(context: CallbackContext) -> None:
    result = await context.api.call(
        context.telegram_id,
        "POST",
        path("requests", context.request_id, "calculations", context.action["c"], "proposals"),
    )
    await consume_action(context.state, context.query.data)
    pid = identifier(result)
    await context.message.answer(
        "Коммерческое предложение готово.",
        reply_markup=await build_keyboard(
            context.state,
            [
                [("📄 Скачать PDF", build_action("pdf", r=context.request_id, p=pid))],
                [("К заявке", build_action("request", r=context.request_id))],
            ],
        ),
    )
    await send_pdf(context.message, context.api, context.telegram_id, context.request_id, pid)


async def handle_pdf_action(context: CallbackContext) -> None:
    await send_pdf(
        context.message, context.api, context.telegram_id, context.request_id, context.action["p"]
    )


async def handle_favorite_action(context: CallbackContext) -> None:
    result = await context.api.call(
        context.telegram_id,
        "POST",
        path("requests", context.request_id, "listings", context.action["l"], "favorite"),
    )
    if context.action.get("edit"):
        await handle_listings_action(context)
        return
    await context.message.answer(
        "⭐ Добавлено в избранное." if result.get("favorite") else "Удалено из избранного."
    )


async def handle_seller_action(context: CallbackContext) -> None:
    await context.message.answer(
        "Выберите язык сообщения продавцу:",
        reply_markup=await build_keyboard(
            context.state,
            [
                [
                    (
                        label,
                        build_action(
                            "seller_language",
                            r=context.request_id,
                            l=context.action["l"],
                            lang=lang,
                        ),
                    )
                ]
                for label, lang in LANGUAGES
            ],
        ),
    )


async def handle_seller_language_action(context: CallbackContext) -> None:
    result = await context.api.call(
        context.telegram_id,
        "POST",
        path("requests", context.request_id, "listings", context.action["l"], "seller-message"),
        json={"language": context.action["lang"]},
    )
    await show(
        context.message,
        "Черновик сообщения продавцу (можно скопировать):\n\n"
        + str(result.get("text", "Текст отсутствует.")),
        await build_keyboard(
            context.state, [[("К заявке", build_action("request", r=context.request_id))]]
        ),
    )


async def handle_import_action(context: CallbackContext) -> None:
    await context.state.update_data(import_request=context.request_id)
    await context.state.set_state(Input.url)
    await context.message.answer("Пришлите ссылку на объявление. /cancel — отмена.")


async def handle_manual_action(context: CallbackContext) -> None:
    await begin_form(context.message, context.state, kind="manual", rid=context.request_id)


async def handle_statuses_action(context: CallbackContext) -> None:
    await context.message.answer(
        "Статус заявки:",
        reply_markup=await build_keyboard(
            context.state,
            [
                [(label, build_action("status", r=context.request_id, value=value))]
                for label, value in STATUSES
            ],
        ),
    )


async def handle_status_action(context: CallbackContext) -> None:
    await context.api.call(
        context.telegram_id,
        "PATCH",
        path("requests", context.request_id),
        json={"status": context.action["value"]},
    )
    await show_request(
        context.message, context.state, context.api, context.telegram_id, context.request_id
    )


async def handle_artifacts_action(context: CallbackContext) -> None:
    await show_artifacts(
        context.message,
        context.state,
        context.api,
        context.telegram_id,
        context.request_id,
        context.action["page"],
    )


async def handle_staff_action(context: CallbackContext) -> None:
    await show_staff(
        context.message,
        context.state,
        context.api,
        context.telegram_id,
        context.action["page"],
        context.request_id,
    )


async def handle_assign_action(context: CallbackContext) -> None:
    await context.api.call(
        context.telegram_id,
        "PATCH",
        path("requests", context.request_id),
        json={"assigned_user_id": context.action["u"]},
    )
    await show_request(
        context.message, context.state, context.api, context.telegram_id, context.request_id
    )


async def handle_rates_action(context: CallbackContext) -> None:
    await show_rates(context.message)


async def handle_me_action(context: CallbackContext) -> None:
    await show_profile(context.message, context.state, context.api, context.telegram_id)


async def handle_staff_edit_action(context: CallbackContext) -> None:
    me = await get_profile(context.api, context.telegram_id)
    if me.get("role") != UserRole.ADMIN:
        raise APIError("Управлять доступом может только администратор.")
    if context.action_name == "staff_new":
        await context.state.update_data(user_values={}, user_target=None, user_step=0)
        await context.state.set_state(Input.user)
        await context.message.answer("Введите Telegram ID сотрудника (число). /cancel — отмена.")
    else:
        rows = [
            [(label, build_action("staff_field", u=context.action["u"], field=key))]
            for label, key in (("Роль", "role"), ("Отдел", "department"), ("Активность", "active"))
        ]
        await context.message.answer(
            "Что изменить?", reply_markup=await build_keyboard(context.state, rows)
        )


async def handle_staff_field_action(context: CallbackContext) -> None:
    await context.state.update_data(
        user_target=context.action["u"], user_field=context.action["field"]
    )
    await context.state.set_state(Input.user)
    await context.message.answer(
        {
            "role": "Роль: manager, supervisor, admin",
            "department": "Введите отдел",
            "active": "Активен? да / нет",
        }[context.action["field"]]
    )


CALLBACK_HANDLERS: dict[str, Callable[[CallbackContext], Awaitable[None]]] = {
    "menu": handle_menu_action,
    "new": handle_new_action,
    "choose": handle_choose_action,
    "history": handle_choose_action,
    "select_request": handle_select_request_action,
    "request": handle_request_action,
    "edit_request": handle_edit_request_action,
    "advanced": handle_advanced_action,
    "review": handle_review_action,
    "edit_field": handle_edit_field_action,
    "save": handle_save_action,
    "retry": handle_retry_action,
    "search": handle_retry_action,
    "monitor": handle_monitor_action,
    "listings": handle_listings_action,
    "details": handle_details_action,
    "photos": handle_details_action,
    "calculate": handle_calculate_action,
    "calc": handle_calc_action,
    "proposal": handle_proposal_action,
    "pdf": handle_pdf_action,
    "favorite": handle_favorite_action,
    "seller": handle_seller_action,
    "seller_language": handle_seller_language_action,
    "import": handle_import_action,
    "manual": handle_manual_action,
    "statuses": handle_statuses_action,
    "status": handle_status_action,
    "artifacts": handle_artifacts_action,
    "staff": handle_staff_action,
    "users": handle_staff_action,
    "assign": handle_assign_action,
    "rates": handle_rates_action,
    "me": handle_me_action,
    "staff_edit": handle_staff_edit_action,
    "staff_new": handle_staff_edit_action,
    "staff_field": handle_staff_field_action,
}

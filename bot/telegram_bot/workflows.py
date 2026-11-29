"""Reusable form, listing and employee presentation workflows."""

from __future__ import annotations

import secrets
from typing import Any

from aiogram.fsm.context import FSMContext
from aiogram.types import (
    BufferedInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from .api import Backend, identifier, items, path
from .contracts import PAGE_SIZE, SORTS, JsonObject, KeyboardRows, UserRole
from .forms import (
    BASIC_FILTERS,
    FILTERS,
    MANUAL,
    REQUIRED_MANUAL,
    normalize_filters,
)
from .states import Input
from .views import (
    ROLE_LABELS,
    SOURCE_LABELS,
    display_listing_page,
    format_filters,
    format_listing,
    format_status,
    show,
)


def build_action(name: str, **kwargs: Any) -> JsonObject:
    return {"a": name, **kwargs}


async def build_keyboard(state: FSMContext, rows: KeyboardRows) -> InlineKeyboardMarkup:
    data = await state.get_data()
    actions = data.get("actions", {})
    result = []
    for row in rows:
        buttons = []
        for label, payload in row:
            token = secrets.token_hex(6)
            actions[token] = payload
            buttons.append(InlineKeyboardButton(text=label[:64], callback_data=token))
        if buttons:
            result.append(buttons)
    await state.update_data(actions=dict(list(actions.items())[-500:]))
    return InlineKeyboardMarkup(inline_keyboard=result)


async def get_profile(api: Backend, user: int) -> JsonObject:
    return await api.call(user, "GET", "me")


async def show_home(message: Message, state: FSMContext) -> None:
    await message.answer(
        "АСТ Авто · подбор и расчёт автомобилей\nВыберите действие:",
        reply_markup=await build_keyboard(
            state,
            [
                [("🔎 Найти авто", build_action("new"))],
                [("🔗 Импорт по ссылке", build_action("import"))],
                [("📄 Сформировать КП", build_action("choose", purpose="proposal", page=1))],
                [("✉️ Сообщение продавцу", build_action("choose", purpose="seller", page=1))],
                [("🗂 История", build_action("history", page=1))],
                [("Курсы валют", build_action("rates"))],
                [("👤 Мой профиль", build_action("me"))],
            ],
        ),
    )


async def begin_form(
    message: Message,
    state: FSMContext,
    *,
    kind: str = "filters",
    rid: str | None = None,
    values: JsonObject | None = None,
) -> None:
    await state.update_data(
        form_kind=kind,
        form_values=values or ({"countries": []} if kind == "filters" else {}),
        field_index=0,
        form_request=rid,
        edit_one=False,
        draft_id=secrets.token_hex(6),
    )
    await state.set_state(Input.form)
    await ask_field(message, state)


def get_form_fields(data: JsonObject) -> tuple[tuple[str, str, str], ...]:
    return (
        MANUAL
        if data["form_kind"] == "manual"
        else (FILTERS if data.get("edit_one") else BASIC_FILTERS)
    )


async def ask_field(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    fields = get_form_fields(data)
    if data["field_index"] >= len(fields):
        await state.set_state(None)
        await review_form(message, state)
        return
    key, label, hint = fields[data["field_index"]]
    required = data["form_kind"] == "manual" and key in REQUIRED_MANUAL
    rows = []
    if key == "countries":
        selected = data["form_values"].get("countries", [])
        rows.append(
            [
                (
                    f"{'✓ ' if country in selected else ''}{country}",
                    build_action(
                        "country", country=country, d=data["draft_id"], i=data["field_index"]
                    ),
                )
                for country in ("RU",)
            ]
        )
        rows.append(
            [("Готово", build_action("country_done", d=data["draft_id"], i=data["field_index"]))]
        )
    if not required:
        rows.append(
            [
                (
                    "Пропустить / очистить",
                    build_action("skip", d=data["draft_id"], i=data["field_index"]),
                )
            ]
        )
    rows.append([("Отмена", build_action("menu"))])
    current = data["form_values"].get(key)
    await message.answer(
        f"{label} · шаг {data['field_index'] + 1}/{len(fields)}\n{hint}\n"
        + (f"Сейчас: {current}\n" if current is not None else "")
        + ("Обязательное поле." if required else "Необязательно; можно пропустить."),
        reply_markup=await build_keyboard(state, rows),
    )


async def advance_form(
    message: Message, state: FSMContext, value: Any, *, skip: bool = False
) -> None:
    data = await state.get_data()
    key = get_form_fields(data)[data["field_index"]][0]
    values = data["form_values"]
    if skip:
        if data["form_kind"] == "manual" and key in REQUIRED_MANUAL:
            await message.answer("Это обязательное поле.")
            return
        values.pop(key, None)
    else:
        values[key] = value
    await state.update_data(form_values=values)
    if data.get("edit_one"):
        await state.set_state(None)
        await review_form(message, state)
    else:
        await state.update_data(field_index=data["field_index"] + 1)
        await ask_field(message, state)


async def review_form(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    rows = [
        [(label, build_action("edit_field", i=index, d=data["draft_id"]))]
        for index, (key, label, _) in enumerate(
            MANUAL if data["form_kind"] == "manual" else FILTERS
        )
        if data["form_kind"] == "manual" or key in {field[0] for field in BASIC_FILTERS}
    ]
    if data["form_kind"] == "filters":
        rows.append([("Дополнительные фильтры", build_action("advanced", d=data["draft_id"]))])
    save_label = (
        "Сохранить автомобиль"
        if data["form_kind"] == "manual"
        else "Сохранить изменения"
        if data.get("form_request")
        else "Подтвердить и начать поиск"
    )
    rows += [
        [(save_label, build_action("save", d=data["draft_id"]))],
        [("Главное меню", build_action("menu"))],
    ]
    await show(
        message,
        "Проверьте данные. Для изменения нажмите на название поля.\n\n"
        + format_filters(data["form_values"])
        + (
            "\nПлощадки: Auto.ru, Авито, Drom · RU; Encar и Bobaedream · KR; mobile.de · DE. "
            "iSeeCars · US; Куфар Авто · BY; Auto.ge · GE; Car Sensor · JP."
            if data["form_kind"] == "filters"
            else ""
        ),
        await build_keyboard(state, rows),
    )


async def show_request(
    message: Message, state: FSMContext, api: Backend, user: int, rid: str
) -> None:
    data = await api.call(user, "GET", path("requests", rid))
    me = await get_profile(api, user)
    rows = [
        [
            ("🔎 Запустить поиск", build_action("search", r=rid)),
            ("Обновить", build_action("request", r=rid)),
        ],
        [
            ("Повторить сбои источников", build_action("retry", r=rid)),
            ("Следить за поиском", build_action("monitor", r=rid)),
        ],
        [
            (
                "🚘 Автомобили",
                build_action("listings", r=rid, page=1, sort="newest"),
            )
        ],
        [
            ("Импорт ссылки", build_action("import", r=rid)),
            ("Ввести авто вручную", build_action("manual", r=rid)),
        ],
        [
            ("Изменить фильтры", build_action("edit_request", r=rid)),
            ("Изменить статус", build_action("statuses", r=rid)),
        ],
        [("Расчёты и КП", build_action("artifacts", r=rid, page=1))],
    ]
    if me.get("role") in {UserRole.ADMIN, UserRole.SUPERVISOR}:
        rows.append([("Назначить ответственного", build_action("users", r=rid, page=1))])
    rows += [[("История", build_action("history", page=1)), ("Главное меню", build_action("menu"))]]
    jobs = data.get("jobs") or []
    tasks = data.get("source_tasks") or []
    text = (
        f"Заявка {rid}\nСтатус: {format_status(data.get('status'))}\n"
        f"Ответственный: {data.get('assigned_user_id', '—')}\n\n"
        + format_filters(normalize_filters(data.get("filters", {})))
    )
    if jobs:
        text += "\n\nПоиск: " + ", ".join(format_status(job.get("status")) for job in jobs[:3])
    for task in tasks:
        text += f"\n• {task.get('source', 'Источник')}: {format_status(task.get('status'))}"
        if task.get("error"):
            text += f" — {task['error']}"
    text += (
        f"\nРасчётов: {len(data.get('calculations', []))} · КП: {len(data.get('proposals', []))}"
    )
    await show(message, text, await build_keyboard(state, rows))


def paginate_rows(rows: list[Any], page: int) -> list[Any]:
    return rows[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]


def build_navigation(
    name: str, page: int, total: int, **kwargs: Any
) -> list[tuple[str, JsonObject]]:
    row = []
    if page > 1:
        row.append(("← Назад", build_action(name, page=page - 1, **kwargs)))
    if page * PAGE_SIZE < total:
        row.append(("Далее →", build_action(name, page=page + 1, **kwargs)))
    return row


async def show_history(
    message: Message,
    state: FSMContext,
    api: Backend,
    user: int,
    page: int,
    purpose: str | None = None,
) -> None:
    rows = items(await api.call(user, "GET", "requests"))
    buttons = []
    for row in paginate_rows(rows, page):
        rid = identifier(row)
        filters = normalize_filters(row.get("filters", {}))
        title = (
            " ".join(str(filters.get(key) or "") for key in ("brand", "model")).strip()
            or "Без марки"
        )
        payload = (
            build_action("request", r=rid)
            if not purpose
            else build_action("select_request", r=rid, purpose=purpose)
        )
        buttons.append([(f"{title} · {format_status(row.get('status'))} · {rid[:8]}", payload)])
    name = "history" if not purpose else "choose"
    buttons += [
        build_navigation(name, page, len(rows), **({"purpose": purpose} if purpose else {})),
        [("Новая заявка", build_action("new")), ("Главное меню", build_action("menu"))],
    ]
    await message.answer(
        ("Выберите заявку" if purpose else "История заявок")
        + f" · страница {page}\n"
        + ("Заявок пока нет." if not rows else ""),
        reply_markup=await build_keyboard(state, buttons),
    )


async def show_profile(message: Message, state: FSMContext, api: Backend, user: int) -> None:
    me = await get_profile(api, user)
    rows = [[("Главное меню", build_action("menu"))]]
    if me.get("role") in {UserRole.ADMIN, UserRole.SUPERVISOR}:
        rows.insert(0, [("Сотрудники", build_action("staff", page=1))])
    await message.answer(
        f"{me.get('name', '—')}\nРоль: {ROLE_LABELS.get(str(me.get('role', '')), '—')}\n"
        f"Отдел: {me.get('department', '—')}\nTelegram ID: {user}",
        reply_markup=await build_keyboard(state, rows),
    )


def listing_keyboard(
    rid: str,
    page: int,
    total: int,
    sort: str,
    source: str | None,
    source_counts: dict[str, int],
    row: JsonObject | None,
    panel: str | None,
) -> KeyboardRows:
    view = {"r": rid, "page": page, "sort": sort, "source": source, "edit": True}

    def browse(**changes: Any) -> JsonObject:
        return build_action("listings", **(view | changes))

    buttons: KeyboardRows = []
    if row:
        lid = identifier(row)
        buttons.append(
            [
                (label, browse(page=target) if target != page else build_action("noop"))
                for label, target in (
                    ("<<", 1),
                    ("<", max(1, page - 1)),
                    (">", min(total, page + 1)),
                    (">>", total),
                )
            ]
        )
        buttons.extend(
            [
                [
                    (
                        "⭐ Убрать из избранного" if row.get("favorite") else "☆ В избранное",
                        build_action("favorite", **view, l=lid),
                    ),
                    ("Рассчитать КП", build_action("calculate", r=rid, l=lid, mode="detailed")),
                ],
                [
                    ("Составить письмо", build_action("seller", r=rid, l=lid)),
                    ("Быстрая оценка", build_action("calculate", r=rid, l=lid, mode="estimate")),
                ],
                [
                    ("Подробнее", build_action("details", r=rid, l=lid)),
                    ("Все фото", build_action("photos", r=rid, l=lid, offset=0)),
                ],
            ]
        )
    if source_counts or source or row:
        buttons.append(
            [
                ("Площадка", browse(panel=None if panel == "sources" else "sources")),
                ("Сортировка", browse(panel=None if panel == "sort" else "sort")),
            ]
        )
    if panel == "sources":
        options = [("Все площадки", browse(source=None, page=1))]
        options.extend(
            (f"{SOURCE_LABELS.get(key, key)} ({count})", browse(source=key, page=1))
            for key, count in source_counts.items()
        )
    elif panel == "sort":
        options = [(label, browse(sort=value, page=1)) for label, value in SORTS]
    else:
        options = []
    buttons.extend(options[i : i + 2] for i in range(0, len(options), 2))
    buttons.append(
        [("Назад к заявке", build_action("request", r=rid)), ("Главное меню", build_action("menu"))]
    )
    return buttons


async def show_listings(
    message: Message,
    state: FSMContext,
    api: Backend,
    user: int,
    rid: str,
    page: int = 1,
    sort: str = "newest",
    *,
    source: str | None = None,
    edit: bool = False,
    panel: str | None = None,
) -> None:
    params: JsonObject = {"page": page, "page_size": 1, "sort": sort, "include_details": "true"}
    if source is not None:
        params["source"] = source
    result = await api.call(user, "GET", path("requests", rid, "listings"), params=params)
    rows = items(result)
    metadata = result if isinstance(result, dict) else {}
    total = metadata.get("total", len(rows))
    if not rows and total and page > total:
        await show_listings(message, state, api, user, rid, total, sort, source=source, edit=edit)
        return
    row = rows[0] if rows else None
    buttons = listing_keyboard(
        rid, page, total, sort, source, metadata.get("source_counts", {}), row, panel
    )
    marketplace = SOURCE_LABELS.get(source, source) if source else "Все площадки"
    sort_label = next(label for label, value in SORTS if value == sort)
    lines = [f"{marketplace} · {sort_label}"]
    if row:
        lines.insert(0, f"Автомобиль {page} из {total}")
        summary = metadata.get("publication_summary", {})
        if sort == "newest" and summary.get("recent") == 0 and summary.get("older", 0) > 0:
            lines.append("Объявлений за последние 30 дней нет — показаны более старые.")
        lines.extend(["", format_listing(row)])
    elif source:
        lines.append("С этой площадки нет объявлений. Выберите другую площадку.")
    else:
        lines.append(
            "Пока нет результатов. Можно импортировать ссылку или ввести авто вручную из заявки."
        )
    markup = await build_keyboard(state, buttons)
    await display_listing_page(message, row, "\n".join(lines), markup, edit=edit)
    if edit and message.reply_markup:
        actions = (await state.get_data()).get("actions", {})
        for old_row in message.reply_markup.inline_keyboard:
            for button in old_row:
                actions.pop(button.callback_data, None)
        await state.update_data(actions=actions)


async def show_artifacts(
    message: Message, state: FSMContext, api: Backend, user: int, rid: str, page: int
) -> None:
    data = await api.call(user, "GET", path("requests", rid))
    entries = [("calc", row) for row in data.get("calculations", [])] + [
        ("pdf", row) for row in data.get("proposals", [])
    ]
    rows = []
    for kind, row in paginate_rows(entries, page):
        label = (
            f"{'Расчёт' if kind == 'calc' else 'КП PDF'} · "
            f"версия {row.get('version', '—')} · {str(row.get('id', ''))[:8]}"
        )
        rows.append(
            [
                (
                    label,
                    build_action(
                        kind,
                        r=rid,
                        **({"c": identifier(row)} if kind == "calc" else {"p": identifier(row)}),
                    ),
                )
            ]
        )
    rows += [
        build_navigation("artifacts", page, len(entries), r=rid),
        [("К заявке", build_action("request", r=rid))],
    ]
    await message.answer(
        "Сохранённые расчёты и коммерческие предложения"
        + ("\nПока нет документов. Откройте автомобили и выполните расчёт." if not entries else ""),
        reply_markup=await build_keyboard(state, rows),
    )


async def consume_action(state: FSMContext, token: str | None) -> None:
    data = await state.get_data()
    actions = data.get("actions", {})
    actions.pop(token, None)
    await state.update_data(actions=actions)


async def send_pdf(message: Message, api: Backend, user: int, rid: str, pid: str) -> None:
    content = await api.call(user, "GET", path("requests", rid, "proposals", pid, "pdf"), pdf=True)
    await message.answer_document(BufferedInputFile(content, filename=f"AST-{pid}.pdf"))


async def show_staff(
    message: Message, state: FSMContext, api: Backend, user: int, page: int, rid: str | None = None
) -> None:
    me = await get_profile(api, user)
    rows = items(await api.call(user, "GET", "users"))
    if rid:
        rows = [row for row in rows if row.get("active", True)]
    buttons = []
    for row in paginate_rows(rows, page):
        payload = (
            build_action("assign", r=rid, u=identifier(row))
            if rid
            else build_action("staff_edit", u=identifier(row))
        )
        label = (
            f"{row.get('name', '—')} · {ROLE_LABELS.get(row.get('role'), '—')} · "
            f"{row.get('department', '')}" + (" · выключен" if not row.get("active", True) else "")
        )
        if rid or me.get("role") == UserRole.ADMIN:
            buttons.append([(label, payload)])
        else:
            await message.answer(label)
    buttons.append(
        build_navigation(
            "users" if rid else "staff", page, len(rows), **({"r": rid} if rid else {})
        )
    )
    if not rid and me.get("role") == UserRole.ADMIN:
        buttons.append([("Добавить сотрудника", build_action("staff_new"))])
    buttons.append(
        [("К заявке", build_action("request", r=rid))]
        if rid
        else [("Главное меню", build_action("menu"))]
    )
    await message.answer(
        "Выберите ответственного:" if rid else "Сотрудники:",
        reply_markup=await build_keyboard(state, buttons),
    )

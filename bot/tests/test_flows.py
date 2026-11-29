import asyncio
import struct
from unittest.mock import AsyncMock

import pytest
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Update
from bot.tests.helpers import click, texts, typed

from telegram_bot import handlers as h
from telegram_bot import workflows as w
from telegram_bot.api import APIError
from telegram_bot.auth import create_dispatcher
from telegram_bot.forms import BASIC_FILTERS, MANUAL, parse_field
from telegram_bot.polling import SearchPoller, search_status
from telegram_bot.views import PLACEHOLDER, format_listing


def test_listing_card_shows_city_or_explicit_unknown():
    assert "Город: Сочи" in format_listing({"city": "Сочи"})
    assert "Город: не указан" in format_listing({})


async def test_full_filter_wizard_edit_confirm_search_and_existing_patch(harness):
    _, session, state, message, api, poller = harness
    await h.begin_new_request(message, state)
    values = ["BMW", "X5", "2020", "2025", "3 500 000", "70000"]
    for value in values:
        await h.handle_form_input(typed(message, value), state)
    assert await state.get_state() is None
    data = await state.get_data()
    assert data["form_values"]["countries"] == []
    assert data["form_values"]["budget_rub"] == "3500000"
    await click(harness, "edit_field", i=1)
    await h.handle_form_input(typed(message, "X3"), state)
    token = await click(harness, "save")
    creation = next(call for call in api.calls if call[1:3] == ("POST", "requests"))
    assert creation[3]["json"]["filters"]["model"] == "X3"
    assert "brand" in creation[3]["json"]["filters"]
    assert "make" not in creation[3]["json"]["filters"]
    assert any(call[2] == "requests/r1/search" for call in api.calls)
    assert poller.started == [(42, 42, "r1")]
    assert token not in (await state.get_data())["actions"]
    await click(harness, "edit_request")
    await click(harness, "edit_field", i=3)
    await h.handle_form_input(typed(message, "4000000"), state)
    await click(harness, "save")
    assert any(
        call[1] == "PATCH"
        and call[3].get("json", {}).get("filters", {}).get("budget_rub") == "4000000"
        for call in api.calls
    )
    assert not any(text.startswith("{") for text in texts(session))


async def test_multiselect_and_optional_fields_and_stale_step(harness):
    bot, session, state, message, api, poller = harness
    await h.begin_new_request(message, state)
    old_token = await click(harness, "skip")
    query = CallbackQuery(
        id="q", from_user=message.from_user, chat_instance="c", message=message, data=old_token
    ).as_(bot)
    await h.handle_callback(query, state, api, poller)
    assert (await state.get_data())["field_index"] == 1
    await click(harness, "skip")
    for _ in range(len(BASIC_FILTERS) - 2):
        await click(harness, "skip")
    await click(harness, "advanced")
    await click(harness, "edit_field", i=2)
    await click(harness, "country", country="RU")
    await click(harness, "country_done")
    assert (await state.get_data())["form_values"]["countries"] == ["RU"]
    assert await state.get_state() is None


async def test_manual_listing_without_json(harness):
    _, session, state, message, api, _ = harness
    await h.begin_form(message, state, kind="manual", rid="r1")
    await h.skip_command(message, state)
    assert (await state.get_data())["field_index"] == 0
    for value in ("BMW", "X5", "25000", "eur", "de"):
        await h.handle_form_input(typed(message, value), state)
    for _ in range(len(MANUAL) - 5):
        await h.skip_command(message, state)
    await click(harness, "save")
    body = next(call[3]["json"]["listing"] for call in api.calls if call[2].endswith("/manual"))
    assert body["source"] == "manual"
    assert body["brand"] == "BMW" and body["currency"] == "EUR"
    assert any(method.__api_method__ == "sendPhoto" for method in session.calls)
    assert "Фото пока нет" in [getattr(method, "caption", None) for method in session.calls]


async def test_local_history_pagination(harness):
    _, session, state, message, api, _ = harness
    api.requests = [
        {"id": f"r{i}", "filters": {"brand": f"Марка{i}"}, "status": "new"} for i in range(12)
    ]
    await w.show_history(message, state, api, 42, 1)
    first_markup = session.calls[-1].reply_markup
    assert "Марка0" in first_markup.inline_keyboard[0][0].text
    await click(harness, "history", page=2)
    second_markup = session.calls[-1].reply_markup
    assert "Марка5" in second_markup.inline_keyboard[0][0].text
    assert api.calls[-1][3] == {}  # Backend request list is not paginated.


async def test_listing_sorts_calculation_proposal_pdf_and_languages(harness):
    _, session, state, message, api, _ = harness
    api.listings = [
        {
            "id": "l1",
            "make": "BMW",
            "model": "X5",
            "url": "https://example.com/car",
            "price": "20000",
            "currency": "EUR",
            "reasons": ["Подходит по бюджету"],
            "estimate": {"total_rub": "3000000"},
        }
    ]
    await w.show_listings(message, state, api, 42, "r1")
    assert api.calls[-1][3]["params"]["sort"] == "newest"
    caption = session.calls[-1].caption
    assert "Сначала свежие" in caption
    assert "Подходит по бюджету" in caption and "BMW" in caption
    await click(harness, "listings", panel="sort")
    await click(harness, "listings", sort="preferences")
    assert api.calls[-1][3]["params"]["sort"] == "preferences"
    await click(harness, "calculate", mode="detailed")
    assert api.calls[-1][3]["json"] == {"mode": "detailed"}
    await click(harness, "proposal")
    assert api.calls[-2][2] == "requests/r1/calculations/c1/proposals"
    assert api.calls[-1][2] == "requests/r1/proposals/p1/pdf"
    assert any(method.__api_method__ == "sendDocument" for method in session.calls)
    await click(harness, "seller")
    actions = (await state.get_data())["actions"].values()
    assert {row["lang"] for row in actions if row["a"] == "seller_language"} == {
        "ru",
        "en",
        "de",
        "ko",
    }
    await click(harness, "seller_language", lang="de")
    assert api.calls[-1][3]["json"] == {"language": "de"}
    assert "Guten Tag!" in texts(session)[-1]
    await click(harness, "favorite")
    assert "⭐ В избранном" in session.calls[-1].media.caption


async def test_browse_and_filter_one_card_in_place(harness):
    bot, session, state, message, api, poller = harness
    api.listings = [
        {
            "id": str(i),
            "title": f"Авто {i}",
            "source": source,
            "photos": [f"https://img.ru/{i}.jpg"],
        }
        for i, source in enumerate(["drom", "avito", "drom", "avito", "avito"])
    ]
    await w.show_listings(message, state, api, 42, "r1")
    assert len(session.calls) == 1
    current = session.calls[-1]
    assert current.__api_method__ == "sendPhoto"
    assert "Автомобиль 1 из 5" in current.caption

    async def press(label):
        nonlocal current
        token = next(
            button.callback_data
            for row in current.reply_markup.inline_keyboard
            for button in row
            if button.text == label
        )
        query = CallbackQuery(
            id="click",
            from_user=message.from_user,
            chat_instance="chat",
            data=token,
            message=message.model_copy(update={"reply_markup": current.reply_markup}),
        ).as_(bot)
        await h.handle_callback(query, state, api, poller)
        changes = session.calls[-1]
        if changes.__api_method__ == "editMessageMedia":
            assert changes.message_id == message.message_id
            current = changes
        return changes

    assert (await press("<")).__api_method__ == "answerCallbackQuery"
    await press(">>")
    assert "Автомобиль 5 из 5" in current.media.caption
    await press("Площадка")
    await press("Авито (3)")
    assert "Автомобиль 1 из 3" in current.media.caption and "Авито ·" in current.media.caption
    await press(">")
    assert current.media.media == "https://img.ru/3.jpg"
    actions = (await state.get_data())["actions"]
    assert {
        actions[b.callback_data]["l"]
        for row in current.reply_markup.inline_keyboard
        for b in row
        if "l" in actions[b.callback_data]
    } == {"3"}
    await press("☆ В избранное")
    assert api.listings[3]["favorite"] and "Автомобиль 2 из 3" in current.media.caption
    await press(">>")
    assert "Автомобиль 3 из 3" in current.media.caption
    assert (await press(">")).__api_method__ == "answerCallbackQuery"
    await press("<")
    await press("<<")
    assert current.media.media == "https://img.ru/1.jpg"
    await press("Сортировка")
    await press("По бюджету")
    assert api.calls[-1][3]["params"] == {
        "page": 1,
        "page_size": 1,
        "include_details": "true",
        "sort": "budget",
        "source": "avito",
    }
    await press("Площадка")
    await press("Все площадки")
    assert "Автомобиль 1 из 5" in current.media.caption
    assert "source" not in api.calls[-1][3]["params"]


async def test_old_listing_fallback_is_explained_and_fetch_time_is_not_publication(harness):
    _, session, state, message, api, _ = harness
    row = {
        "id": "l1",
        "brand": "Toyota",
        "model": "Camry",
        "price": "1000000",
        "currency": "RUB",
        "published_at": "2026-01-01T00:00:00Z",
    }
    api.call = AsyncMock(
        return_value={
            "items": [row],
            "total": 1,
            "publication_summary": {"recent": 0, "older": 1, "unknown": 0},
        }
    )
    await w.show_listings(message, state, api, 42, "r1")
    assert "Опубликовано: 01.01.2026" in session.calls[-1].caption
    assert "показаны более старые" in session.calls[-1].caption
    assert "дата неизвестна" in format_listing({"fetched_at": "2026-11-26T12:00:00Z"})


async def test_history_restores_calculations_proposals_retry_and_assignment(harness):
    _, session, state, message, api, poller = harness
    api.calculations = [{"id": "c1", "version": 1, "data": {"total_rub": "3000000"}}]
    api.proposals = [{"id": "p1", "version": 1}]
    await w.show_request(message, state, api, 42, "r1")
    await click(harness, "artifacts")
    await click(harness, "calc")
    assert "3 000 000" in texts(session)[-1]
    await click(harness, "pdf")
    await click(harness, "retry")
    assert poller.started
    await click(harness, "users")
    await click(harness, "assign")
    assert any(
        call[1] == "PATCH" and call[3].get("json") == {"assigned_user_id": "u1"}
        for call in api.calls
    )


async def test_import_and_admin_management(harness):
    _, session, state, message, api, _ = harness
    api.requests = [{"id": "r1", "filters": {}}]
    await w.show_home(message, state)
    await click(harness, "import")
    await h.import_url(typed(message, "not a URL"), state, api)
    assert await state.get_state() == h.Input.url.state
    await h.import_url(typed(message, "https://example.com/car"), state, api)
    assert api.calls[-1][1:3] == ("POST", "import")
    await click(harness, "calculate", mode="detailed")
    assert api.calls[-1][2] == "requests/r1/listings/l1/calculate"
    await w.show_request(message, state, api, 42, "r1")
    await click(harness, "import", r="r1")
    await h.import_url(typed(message, "https://example.com/car"), state, api)
    assert api.calls[-1][2] == "requests/r1/import"
    await w.show_staff(message, state, api, 42, 1)
    await click(harness, "staff_new")
    for value in ("99", "Новый менеджер", "manager", "AST", "да"):
        await h.handle_user_input(typed(message, value), state, api)
    assert any(
        call[1:3] == ("POST", "users") and call[3]["json"]["telegram_id"] == 99
        for call in api.calls
    )
    await click(harness, "staff_edit")
    await click(harness, "staff_field", field="active")
    await h.handle_user_input(typed(message, "нет"), state, api)
    assert any(
        call[1] == "PATCH" and call[2].startswith("users/") and call[3]["json"] == {"active": False}
        for call in api.calls
    )


@pytest.mark.parametrize("value", ["nan", "Infinity", "-1", "no"])
def test_invalid_budget(value):
    with pytest.raises(ValueError):
        parse_field("budget_rub", value)


def test_alias_display_placeholder_and_job_status():
    assert "BMW" in format_listing({"make": "BMW", "model": "X5"})
    assert "BMW" in format_listing({"brand": "BMW", "model": "X5"})
    assert PLACEHOLDER.startswith(b"\x89PNG")
    assert struct.unpack("!II", PLACEHOLDER[16:24]) == (640, 360)
    assert search_status({"status": "searching", "jobs": [{"status": "partial"}]}) == "partial"
    assert search_status({"status": "completed", "jobs": []}) == "unknown"


async def test_search_polling_partial_auto_results_and_shutdown(harness):
    bot, _, _, _, api, _ = harness
    api.status = "partial"
    result = AsyncMock()
    poller = SearchPoller(api, bot, interval=0, attempts=2, on_results=result)
    assert poller.start(42, 42, "r1")
    assert not poller.start(42, 42, "r1")
    await asyncio.gather(*poller.tasks.values())
    result.assert_awaited_once_with(42, 42, "r1")
    await asyncio.sleep(0)
    api.status = "running"
    poller.interval = 100
    poller.start(42, 42, "r1")
    await poller.close()
    assert not poller.tasks


async def test_dispatcher_fsm_registration_and_private_chat_filter(harness):
    bot, session, _, message, api, poller = harness
    dp = create_dispatcher(storage=MemoryStorage())
    dp.include_router(h.router)
    await dp.feed_update(
        bot, Update(update_id=0, message=typed(message, "/start")), api=api, poller=poller
    )
    assert api.calls[0][:3] == (42, "GET", "me")
    assert "Выберите действие" in texts(session)[-1]
    await dp.feed_update(
        bot, Update(update_id=1, message=typed(message, "/new")), api=api, poller=poller
    )
    assert any("Марка" in text for text in texts(session))
    await dp.feed_update(
        bot, Update(update_id=2, message=typed(message, "BMW")), api=api, poller=poller
    )
    assert "Модель" in texts(session)[-1]
    await dp.feed_update(
        bot, Update(update_id=3, message=typed(message, "/cancel")), api=api, poller=poller
    )
    assert "Выберите действие" in texts(session)[-1]
    before = len(session.calls)
    group = message.model_copy(
        update={
            "chat": message.chat.model_copy(update={"type": "group", "id": -42}),
            "text": "/new",
        }
    ).as_(bot)
    await dp.feed_update(bot, Update(update_id=4, message=group), api=api, poller=poller)
    assert len(session.calls) == before
    # An unauthorized update must not even load or mutate the FSM state.
    state = dp.fsm.get_context(bot=bot, chat_id=42, user_id=42)
    await state.set_state(h.Input.form)
    await state.update_data(form_values={"brand": "BMW"})
    snapshot = await state.get_data()
    get_state = AsyncMock(wraps=dp.storage.get_state)
    dp.storage.get_state = get_state
    original_call = api.call
    api.call = AsyncMock(side_effect=APIError("Нет доступа"))
    await dp.feed_update(
        bot, Update(update_id=5, message=typed(message, "/new")), api=api, poller=poller
    )
    api.call.assert_awaited_once_with(42, "GET", "me")
    get_state.assert_not_awaited()
    assert await state.get_data() == snapshot
    assert texts(session)[-1] == "Нет доступа"
    query = CallbackQuery(
        id="denied",
        from_user=message.from_user,
        chat_instance="chat",
        data="any-token",
        message=message,
    ).as_(bot)
    await dp.feed_update(bot, Update(update_id=6, callback_query=query), api=api, poller=poller)
    get_state.assert_not_awaited()
    assert session.calls[-1].show_alert is True
    api.call = original_call
    await dp.fsm.close()


@pytest.mark.parametrize(
    "value",
    [
        "http://example.com/car",
        "https://user:pass@example.com/car",
        "https://example.com:8443/car",
        "https://127.0.0.1/car",
        "https://localhost/car",
        "https://example.internal/car",
        "https://example.com/car name",
        "https://[invalid/car",
    ],
)
def test_source_url_rejects_backend_invalid_urls(value):
    with pytest.raises(ValueError):
        parse_field("source_url", value)


def test_source_url_normalizes_https_and_removes_fragment():
    assert parse_field("source_url", "https://EXAMPLE.COM/car#photo") == "https://example.com/car"


async def test_details_refresh_all_facts_full_description_and_warning(harness):
    _, session, _, message, api, _ = harness
    description = "Полное описание продавца. " * 400
    api.listings = [
        {
            "id": "l1",
            "brand": "BMW",
            "model": "X5",
            "fuel_type": "petrol",
            "transmission": "automatic",
            "engine_volume_cm3": None,
            "enrichment_warning": "Сайт временно недоступен",
            "extra": {
                "engine_volume_display": "3,0 л",
                "attributes": {
                    "ПТС": "Оригинал",
                    "Таможня": "Растаможен",
                    "Налог": "45 750 ₽",
                    "Привод": "Полный",
                },
                "equipment": ["Панорама", "Обогрев сидений"],
                "description_original": description,
            },
        }
    ]
    await w.show_listings(message, harness[2], api, 42, "r1")
    before = len(session.calls)
    await click(harness, "details")
    assert api.calls[-1] == (42, "GET", "requests/r1/listings/l1", {"params": {"refresh": "true"}})
    chunks = [call.text for call in session.calls[before:] if getattr(call, "text", None)]
    combined = "".join(chunks)
    assert description in combined
    assert "Двигатель: 3,0 л" in combined and "Бензин" in combined and "Автомат" in combined
    assert "ПТС: Оригинал" in combined and "Налог: 45 750 ₽" in combined
    assert "Таможня: Растаможен" in combined and "Обогрев сидений" in combined
    assert "Сайт временно недоступен" in combined
    assert all(len(chunk) <= 3500 for chunk in chunks)


async def test_photo_gallery_loads_full_card_then_pages_saved_photos(harness):
    _, session, state, message, api, _ = harness
    photos = [f"https://example.com/{i}.jpg" for i in range(21)]
    api.listings = [{"id": "l1", "photos": photos + [photos[0]]}]
    await w.show_listings(message, state, api, 42, "r1")
    await click(harness, "photos", offset=0)
    assert api.calls[-1][-1] == {"params": {"refresh": "true"}}
    albums = [call for call in session.calls if call.__api_method__ == "sendMediaGroup"]
    assert len(albums) == 1 and len(albums[0].media) == 10
    assert api.calls[-1] == (42, "GET", "requests/r1/listings/l1", {"params": {"refresh": "true"}})
    await click(harness, "photos", offset=10)
    albums = [call for call in session.calls if call.__api_method__ == "sendMediaGroup"]
    assert len(albums) == 2 and len(albums[1].media) == 10
    await click(harness, "photos", offset=20)
    assert session.calls[-2].__api_method__ == "sendPhoto"
    assert session.calls[-2].photo == photos[20]
    assert "из 21" in texts(session)[-1]


def test_short_card_keeps_estimate_compact_and_calculation_keeps_warnings():
    from telegram_bot.views import format_calculation

    estimate = {
        "total_rub": "3000000",
        "demonstration": True,
        "warnings": ["Уточните точный объём двигателя", "Уточните доставку"],
        "assumptions": {"missing_attributes": ["engine_volume_cm3"]},
    }
    text = format_listing(
        {
            "brand": "BMW",
            "model": "X5",
            "fuel_type": "petrol",
            "transmission": "automatic",
            "estimate": estimate,
            "extra": {"engine_volume_display": "3,0 л"},
        }
    )
    assert "3 000 000 ₽" in text
    assert text.count("Демонстрационная оценка") == 1
    assert "Уточните" not in text and "engine_volume_cm3" not in text
    assert "Двигатель: 3,0 л" in text
    assert "Бензин" in text and "Автомат" in text
    calculation = format_calculation(estimate)
    assert all(warning in calculation for warning in estimate["warnings"])

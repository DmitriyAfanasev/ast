from __future__ import annotations

import struct
import zlib
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import BufferedInputFile, InlineKeyboardMarkup, InputMediaPhoto, Message

from .forms import LABELS

STATUS_LABELS = {
    "new": "Новая",
    "searching": "Поиск",
    "in_progress": "В работе",
    "proposal_sent": "КП отправлено",
    "completed": "Завершена",
    "cancelled": "Отменена",
    "pending": "В очереди",
    "running": "Выполняется",
    "failed": "Ошибка",
    "partial": "Частично завершён",
}
ROLE_LABELS = {"manager": "Менеджер", "supervisor": "Руководитель", "admin": "Администратор"}
SOURCE_LABELS = {
    "avito": "Авито",
    "manual": "Ручной ввод",
    "auto_ru": "Auto.ru",
    "drom": "Drom",
    "iseecars": "iSeeCars",
    "bobaedream": "Bobaedream",
    "kufar": "Куфар Авто",
    "auto_ge": "Auto.ge",
    "carsensor": "Car Sensor",
    "encar": "Encar",
    "encor": "Encar",
    "mobile_de": "mobile.de",
    "mobile": "mobile.de",
}
COST_LABELS = {
    "vehicle": "Автомобиль",
    "logistics": "Доставка",
    "duty": "Оценка пошлины",
    "recycling": "Оценка утильсбора",
    "paperwork": "Документы и сертификация",
    "commission": "Комиссия",
    "contingency": "Резерв",
}


def format_status(value: Any) -> str:
    return STATUS_LABELS.get(value, str(value or "—"))


def format_warning(value: Any) -> str:
    value = str(value)
    if value.startswith("Illustrative estimate only"):
        return "Предварительная оценка: уточните курс валют, доставку, налоги, пошлины и утильсбор."
    if value.startswith("Vehicle condition, availability"):
        return "Состояние, наличие автомобиля и слова продавца требуют проверки."
    if value.startswith("Missing critical attribute: "):
        field = value.split(": ", 1)[1]
        return "Не указан важный параметр: " + LABELS.get(field, field)
    return value


def get_first_value(data: dict[str, Any], *keys: str, default: Any = "—") -> Any:
    for key in keys:
        if data.get(key) is not None and data[key] != "":
            return data[key]
    return default


def format_money(value: Any, currency: str = "₽") -> str:
    try:
        return f"{Decimal(str(value)):,.0f} {currency}".replace(",", " ")
    except (ValueError, InvalidOperation):
        return "—"


def format_filters(values: dict[str, Any]) -> str:
    lines = []
    for key, value in values.items():
        if value is not None:
            text = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
            lines.append(f"{LABELS.get(key, key)}: {text}")
    return "\n".join(lines) or "Ограничения не заданы"


def format_calculation(data: dict[str, Any]) -> str:
    nested = data.get("data")
    details = nested if isinstance(nested, dict) else data
    currency = "₽" if "total_rub" in details else details.get("currency", "₽")
    total = format_money(get_first_value(details, "total_rub", "total"), currency)
    lines = ["💰 Расчёт стоимости", f"Итого: {total}"]
    for row in details.get("lines", details.get("breakdown", [])) or []:
        if isinstance(row, dict):
            label = COST_LABELS.get(
                str(row.get("code", "")), get_first_value(row, "label", "name", "code")
            )
            amount = format_money(row.get("amount"), row.get("currency", "₽"))
            lines.append(f"• {label}: {amount}")
    assumptions = details.get("assumptions", {})
    if isinstance(assumptions, dict) and assumptions.get("exchange_rate"):
        lines.append(
            f"Курс расчёта: 1 {assumptions.get('source_currency', '')} = "
            f"{assumptions['exchange_rate']} ₽"
        )
    warnings = details.get("warnings", [])
    if isinstance(warnings, str):
        warnings = [warnings]
    lines.extend(f"⚠ {format_warning(warning)}" for warning in warnings)
    if details.get("demonstration"):
        lines.append("⚠ Демонстрационный расчёт")
    return "\n".join(lines)


ENUM_LABELS = {
    "petrol": "Бензин",
    "gasoline": "Бензин",
    "diesel": "Дизель",
    "electric": "Электро",
    "hybrid": "Гибрид",
    "automatic": "Автомат",
    "manual": "Механика",
    "robot": "Робот",
    "robotic": "Робот",
    "cvt": "Вариатор",
    "awd": "Полный",
    "4wd": "Полный",
    "fwd": "Передний",
    "rwd": "Задний",
    "black": "Чёрный",
    "white": "Белый",
    "silver": "Серебристый",
    "gray": "Серый",
    "grey": "Серый",
    "suv": "Внедорожник",
    "sedan": "Седан",
}


def format_enum(value: Any) -> Any:
    return ENUM_LABELS.get(str(value).lower(), value)


def format_listing(row: dict[str, Any]) -> str:
    title = get_first_value(row, "title", default="") or " ".join(
        str(get_first_value(row, key, alias, default=""))
        for key, alias in (("brand", "make"), ("model", "model"))
    )
    extra = row.get("extra") or {}
    volume = get_first_value(row, "engine_volume_cm3", "engine_cc", default=None)
    engine = f"{volume} см³" if volume is not None else extra.get("engine_volume_display", "—")
    attributes = extra.get("attributes") or {}
    color = row.get("color") or attributes.get("Цвет") or extra.get("color") or "—"
    lines = [
        f"🚘 {title}",
        "Источник: " + SOURCE_LABELS.get(str(row.get("source")), row.get("source") or "—"),
        f"Год: {get_first_value(row, 'year')}",
        f"Пробег: {get_first_value(row, 'mileage_km')} км",
        f"Цена продавца: {format_money(get_first_value(row, 'price'), row.get('currency', ''))}",
        f"Страна: {get_first_value(row, 'country')}",
        f"Город: {get_first_value(row, 'city', default='не указан')}",
        f"Топливо: {format_enum(get_first_value(row, 'fuel_type', 'fuel'))}",
        f"Двигатель: {engine}",
        f"Мощность: {get_first_value(row, 'power_hp')} л.с.",
        f"Коробка: {format_enum(get_first_value(row, 'transmission'))}",
        f"Цвет: {format_enum(color)}",
    ]
    for label, key, source_label in (
        ("Привод", "drivetrain", "Привод"),
        ("Тип кузова", "body_type", "Кузов"),
        ("Владельцы", "owners", "Владельцы"),
        ("Руль", "steering", "Руль"),
        ("Поколение", "generation", "Поколение"),
        ("Комплектация", "equipment_display", "Комплектация"),
    ):
        value = (
            attributes.get(label) or attributes.get(source_label) or row.get(key) or extra.get(key)
        )
        if value is not None and value != "":
            lines.append(f"{label}: {format_enum(value)}")
    if row.get("enrichment_warning"):
        lines.append("⚠ " + str(row["enrichment_warning"]))
    try:
        published = datetime.fromisoformat(str(row.get("published_at") or ""))
        publication_label = published.strftime("%d.%m.%Y")
    except ValueError:
        publication_label = "дата неизвестна"
    lines.insert(2, f"Опубликовано: {publication_label}")
    estimate = row.get("estimate") or {}
    if isinstance(estimate, dict) and estimate:
        currency = "₽" if "total_rub" in estimate else estimate.get("currency", "₽")
        total = format_money(get_first_value(estimate, "total_rub", "total"), currency)
        lines.append(f"Под ключ, оценка: {total}")
        if estimate.get("demonstration"):
            lines.append("⚠ Демонстрационная оценка")
    reasons = row.get("reasons") or []
    if isinstance(reasons, str):
        reasons = [reasons]
    if reasons:
        lines.append("Почему подходит: " + "; ".join(map(str, reasons)))
    url = get_first_value(row, "source_url", "url", default="")
    if url:
        lines.append(str(url))
    description = get_first_value(
        row, "description_ru", "description_original", "description", default=""
    )
    if description:
        lines.append("Описание: " + str(description)[:1000])
    if row.get("favorite"):
        lines.append("⭐ В избранном")
    if row.get("demonstration") or row.get("freshness") == "demonstration":
        lines.append("⚠ Демонстрационное объявление")
    return "\n".join(lines)


def extract_photo_urls(row: dict[str, Any]) -> list[str]:
    photos = row.get("photos") or row.get("images") or (row.get("extra") or {}).get("photos") or []
    result = []
    for photo in photos:
        url = photo.get("url") if isinstance(photo, dict) else photo
        if isinstance(url, str) and url.startswith(("https://", "http://")) and url not in result:
            result.append(url)
    return result


def format_listing_details(row: dict[str, Any]) -> str:
    extra = row.get("extra") or {}
    summary = dict(row)
    for key in ("description_ru", "description_original", "description", "enrichment_warning"):
        summary.pop(key, None)
    lines = [format_listing(summary)]
    displayed = set(lines[0].splitlines())
    facts = []
    for key, label in (
        ("pts", "ПТС"),
        ("documents", "Документы"),
        ("condition", "Состояние"),
        ("location", "Местонахождение"),
    ):
        value = row.get(key)
        if value is None:
            value = extra.get(key)
        if value is not None and value != "":
            facts.append(f"{label}: {format_enum(value)}")
    attributes = extra.get("attributes") or {}
    for label, value in attributes.items():
        if value is not None and value != "":
            facts.append(f"{label}: {format_enum(value)}")
    remaining = [fact for fact in facts if fact not in displayed]
    if remaining:
        lines.extend(["Характеристики с сайта:", *remaining])
    equipment = extra.get("equipment") or row.get("equipment")
    if equipment:
        lines.append(
            "Комплектация: "
            + ("; ".join(map(str, equipment)) if isinstance(equipment, list) else str(equipment))
        )
    for key, label in (
        ("description_original", "Описание продавца"),
        ("description_ru", "Описание на русском"),
    ):
        value = row.get(key) or extra.get(key)
        if value:
            lines.append(f"{label}: {format_enum(value)}")
    if not (row.get("description_original") or extra.get("description_original")) and row.get(
        "description"
    ):
        lines.append("Описание продавца: " + str(row["description"]))
    warning = row.get("enrichment_warning") or extra.get("enrichment_warning")
    if warning:
        lines.append("⚠ Не удалось полностью обновить подробности: " + str(warning))
    lines.append(
        "Показаны данные объявления. «—» означает, что параметр не указан. "
        "Сведения продавца и состояние автомобиля требуют проверки."
    )
    return "\n".join(lines)


def create_placeholder_image() -> bytes:
    """A local PNG car silhouette; no external image dependency or tracking."""
    width, height = 640, 360
    rows = []
    for y in range(height):
        row = bytearray()
        for x in range(width):
            color = (237, 241, 246)
            if (125 <= x <= 515 and 180 <= y <= 249) or (210 <= x <= 425 and 125 <= y <= 190):
                color = (128, 145, 164)
            if 229 <= x <= 405 and 142 <= y <= 177:
                color = (212, 223, 234)
            if (x - 210) ** 2 + (y - 247) ** 2 < 30**2 or (x - 440) ** 2 + (y - 247) ** 2 < 30**2:
                color = (62, 76, 94)
            row.extend(color)
        rows.append(b"\0" + row)

    def build_png_chunk(name: bytes, data: bytes) -> bytes:
        return (
            struct.pack("!I", len(data))
            + name
            + data
            + struct.pack("!I", zlib.crc32(name + data) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + build_png_chunk(b"IHDR", struct.pack("!2I5B", width, height, 8, 2, 0, 0, 0))
        + build_png_chunk(b"IDAT", zlib.compress(b"".join(rows)))
        + build_png_chunk(b"IEND", b"")
    )


PLACEHOLDER = create_placeholder_image()


async def show(message: Message, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    for offset in range(0, max(1, len(text)), 3500):
        await message.answer(
            text[offset : offset + 3500] or "Нет данных.",
            reply_markup=markup if offset + 3500 >= len(text) else None,
        )


async def display_listing_page(
    message: Message,
    row: dict[str, Any] | None,
    text: str,
    markup: InlineKeyboardMarkup,
    *,
    edit: bool,
) -> None:
    if not row and not message.photo:
        if edit:
            await message.edit_text(text, reply_markup=markup)
        else:
            await message.answer(text, reply_markup=markup)
        return

    # Telegram limits photo captions to 1024 characters. Full text is available in «Подробнее».
    caption = text if len(text) <= 1024 else text[:1023] + "…"
    urls = extract_photo_urls(row or {})

    async def display(photo: str | BufferedInputFile) -> None:
        if edit:
            await message.edit_media(
                InputMediaPhoto(media=photo, caption=caption), reply_markup=markup
            )
        else:
            await message.answer_photo(photo, caption=caption, reply_markup=markup)

    if urls:
        try:
            await display(urls[0])
            return
        except TelegramBadRequest as exc:
            if "not modified" in exc.message.lower():
                return
    await display(BufferedInputFile(PLACEHOLDER, filename="no-photo.png"))


async def send_listing_card(
    message: Message, row: dict[str, Any], markup: InlineKeyboardMarkup | None
) -> None:
    photos = row.get("photos") or row.get("images") or []
    photo = photos[0] if isinstance(photos, list) and photos else None
    if isinstance(photo, dict):
        photo = photo.get("url")
    if not isinstance(photo, str) or not photo.startswith(("https://", "http://")):
        photo = BufferedInputFile(PLACEHOLDER, filename="no-photo.png")
    try:
        await message.answer_photo(
            photo, caption="Фото автомобиля" if isinstance(photo, str) else "Фото пока нет"
        )
    except TelegramBadRequest:
        await message.answer_photo(
            BufferedInputFile(PLACEHOLDER, filename="no-photo.png"), caption="Фото недоступно"
        )
    await show(message, format_listing(row), markup)

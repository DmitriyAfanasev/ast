"""Bot-owned form metadata; no imports from the backend application."""

import ipaddress
import re
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from .contracts import FormValidationError

FILTERS = (
    ("brand", "Марка", "Например, BMW. Модель указывается следующим шагом."),
    ("model", "Модель", "Например, X5"),
    (
        "countries",
        "Страны поиска",
        "RU — Auto.ru, Авито и Drom. KR — Encar и Bobaedream. DE — mobile.de. "
        "US — iSeeCars. BY — Куфар Авто. GE — Auto.ge. JP — Car Sensor. "
        "Можно выбрать несколько стран.",
    ),
    ("budget_rub", "Бюджет под ключ, ₽", "Например, 3500000"),
    ("year_from", "Год от", "Например, 2020"),
    ("year_to", "Год до", "Например, 2025"),
    ("max_mileage_km", "Максимальный пробег, км", "Например, 70000"),
    ("fuel_type", "Топливо", "Например, бензин, дизель, гибрид, электро"),
    ("engine_volume_cm3", "Объём двигателя, см³", "Например, 1998"),
    ("power_hp", "Мощность, л.с.", "Например, 190"),
    ("transmission", "Коробка передач", "Например, автомат"),
    ("color", "Цвет", "Например, чёрный"),
    ("preferences", "Дополнительные пожелания", "Комплектация, состояние и другие пожелания"),
)
BASIC_FILTER_KEYS = ("brand", "model", "year_from", "year_to", "budget_rub", "max_mileage_km")
BASIC_FILTERS = tuple(
    next(field for field in FILTERS if field[0] == key) for key in BASIC_FILTER_KEYS
)

MANUAL = (
    ("brand", "Марка", "Например, BMW"),
    ("model", "Модель", "Например, X5"),
    ("price", "Цена продавца", "Например, 25000"),
    ("currency", "Валюта", "Трёхбуквенный код: EUR, USD, KRW, RUB"),
    ("country", "Страна автомобиля", "Двухбуквенный код: DE, KR, US"),
    ("city", "Город", "Например, Москва. Можно пропустить, если неизвестен."),
    ("year", "Год выпуска", "Например, 2021"),
    ("mileage_km", "Пробег, км", "Например, 45000"),
    ("fuel_type", "Топливо", "Например, бензин"),
    ("engine_volume_cm3", "Объём двигателя, см³", "Например, 1998"),
    ("power_hp", "Мощность, л.с.", "Например, 190"),
    ("transmission", "Коробка передач", "Например, автомат"),
    ("color", "Цвет", "Например, чёрный"),
    ("source_url", "Ссылка на объявление", "Ссылка https, если есть"),
    ("description", "Описание", "Состояние, комплектация и примечания"),
)
REQUIRED_MANUAL = {"brand", "model", "price", "currency", "country"}
LABELS = {key: label for key, label, _ in FILTERS + MANUAL}
LABELS.update(
    {
        "price_min": "Цена продавца от",
        "price_max": "Цена продавца до",
        "limit": "Лимит результатов",
        "description_original": "Описание",
        "description_ru": "Описание на русском",
    }
)
ALIASES = {
    "make": "brand",
    "year_min": "year_from",
    "year_max": "year_to",
    "mileage_max": "max_mileage_km",
    "fuel": "fuel_type",
    "engine_cc": "engine_volume_cm3",
    "url": "source_url",
    "additional_wishes": "preferences",
}


def normalize_filters(values: dict[str, Any]) -> dict[str, Any]:
    result = dict(values)
    for old, begin_new_request in ALIASES.items():
        if old in result:
            result.setdefault(begin_new_request, result.pop(old))
    return {key: value for key, value in result.items() if value is not None}


def parse_field(key: str, text: str) -> Any:
    value: Any
    text = text.strip()
    if not text:
        raise FormValidationError("Введите значение или нажмите «Пропустить».")
    if key in {"budget_rub", "price", "power_hp"}:
        try:
            value = Decimal(text.replace(" ", "").replace(",", "."))
        except InvalidOperation:
            raise FormValidationError("Введите число, например 25000.") from None
        if not value.is_finite() or value < 0 or (key != "price" and value == 0):
            raise FormValidationError("Введите положительное конечное число.")
        return format(value, "f")
    if key in {"year", "year_from", "year_to", "max_mileage_km", "mileage_km", "engine_volume_cm3"}:
        try:
            value = int(text.replace(" ", ""))
        except ValueError:
            raise FormValidationError("Введите целое число.") from None
        if key.startswith("year") and not 1886 <= value <= 2100:
            raise FormValidationError("Год должен быть от 1886 до 2100.")
        if value < 0 or (key == "engine_volume_cm3" and value == 0):
            raise FormValidationError("Значение вне допустимого диапазона.")
        return value
    if key == "countries":
        codes = [part.strip().upper() for part in re.split(r"[,;\s]+", text) if part.strip()]
        if not codes or any(not re.fullmatch(r"[A-Z]{2}", code) for code in codes):
            raise FormValidationError("Введите двухбуквенные коды через запятую: DE, KR.")
        return list(dict.fromkeys(codes))
    if key in {"country", "currency"}:
        value = text.upper()
        if not re.fullmatch(r"[A-Z]{2}" if key == "country" else r"[A-Z]{3}", value):
            raise FormValidationError("Неверный код страны или валюты.")
        return value
    if key == "source_url":
        if len(text) > 2048 or re.search(r"[\s\\\x00-\x1f\x7f]", text):
            raise FormValidationError("Нужна публичная HTTPS-ссылка без пробелов.")
        try:
            parsed = urlsplit(text)
            host = (parsed.hostname or "").encode("idna").decode("ascii").lower()
            port = parsed.port
        except (ValueError, UnicodeError):
            raise FormValidationError("Некорректная ссылка.") from None
        if parsed.scheme != "https" or not host or parsed.username or parsed.password:
            raise FormValidationError("Нужна HTTPS-ссылка без логина и пароля.")
        if port not in (None, 443) or host.endswith("."):
            raise FormValidationError("Нужен стандартный HTTPS-порт и публичный адрес.")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            if (
                "." not in host
                or host.endswith((".localhost", ".local", ".internal", ".test"))
                or host.split(".")[-1].isdigit()
                or not all(
                    re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
                    for part in host.split(".")
                )
            ):
                raise FormValidationError("Нужен публичный адрес объявления.") from None
        else:
            if not address.is_global:
                raise FormValidationError("Локальные адреса не поддерживаются.")
        query = parsed.query
        if (
            host == "www.iseecars.com"
            and parsed.path == "/cars-for-sale"
            and not query
            and re.fullmatch(r"id=[A-Za-z0-9_-]{12,80}={0,2}", parsed.fragment)
        ):
            query = parsed.fragment
        return urlunsplit(("https", parsed.netloc.lower(), parsed.path, query, ""))
    maximum = (
        3000 if key in {"preferences", "description"} else 2048 if key == "source_url" else 100
    )
    if len(text) > maximum:
        raise FormValidationError(f"Максимум {maximum} символов.")
    return text


def validate_ranges(values: dict[str, Any]) -> None:
    if values.get("year_from") is not None and values.get("year_to") is not None:
        if values["year_from"] > values["year_to"]:
            raise FormValidationError("Год «от» не должен превышать год «до».")

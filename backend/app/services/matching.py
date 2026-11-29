"""Explainable, deterministic matching, independent of source and UI."""

from decimal import Decimal
from typing import Any

from app.domain.enums import CalculationMode
from app.domain.schemas import CarListing
from app.pricing.engine import PricingEngine


def match_reasons(listing: dict[str, Any], filters: dict[str, Any]) -> list[str]:
    reasons = []
    if filters.get("brand"):
        reasons.append(f"Марка: {listing.get('brand', 'не указана')}")
    if filters.get("model"):
        reasons.append(f"Модель: {listing.get('model', 'не указана')}")
    if filters.get("year_from") or filters.get("year_to"):
        reasons.append(f"Год {listing.get('year')} входит в заданный диапазон")
    if filters.get("max_mileage_km") is not None:
        reasons.append(f"Пробег {listing.get('mileage_km')} км не превышает ограничение")
    if filters.get("countries"):
        reasons.append(f"Страна {listing.get('country')} включена в поиск")
    for field, label in (("fuel_type", "Топливо"), ("transmission", "КПП"), ("color", "Цвет")):
        if filters.get(field):
            reasons.append(f"{label}: {listing.get(field)}")
    if filters.get("budget_rub"):
        total = (
            PricingEngine()
            .calculate(CarListing.model_validate(listing), CalculationMode.ESTIMATE)
            .total_rub
        )
        budget = Decimal(str(filters["budget_rub"]))
        reasons.append(f"Тестовая оценка {total:,.0f} ₽ в пределах бюджета {budget:,.0f} ₽")
    if filters.get("preferences"):
        haystack = " ".join(
            str(listing.get(key) or "")
            for key in ("description_original", "description_ru", "equipment")
        ).casefold()
        matches = [word for word in filters["preferences"].split() if word.casefold() in haystack]
        reasons.append(
            "Совпадения пожеланий: " + ", ".join(matches)
            if matches
            else "Дополнительные пожелания требуют проверки менеджером"
        )
    reasons.append(
        "Демонстрационные данные; автомобиль не продаётся"
        if listing.get("demonstration")
        else "Характеристики источника не проверены"
    )
    return reasons

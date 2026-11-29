"""On-demand listing details, independent of customer search criteria."""

from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.config import Settings
from app.domain.errors import InvalidListing
from app.domain.listing_data import merge_listing_data
from app.domain.schemas import CarListing
from app.providers.import_markets import MARKETS
from app.services.imports import resolve_listing


def has_recent_details(data: dict[str, Any], *, now: datetime | None = None) -> bool:
    if (data.get("extra") or {}).get("details_status") == "partial":
        return False
    value = (data.get("extra") or {}).get("details_fetched_at")
    if not isinstance(value, str):
        return False
    try:
        timestamp = datetime.fromisoformat(value)
        return timestamp.tzinfo is not None and (now or datetime.now(UTC)) - timestamp < timedelta(
            minutes=5
        )
    except (TypeError, ValueError):
        return False


async def enrich_listing(data: dict[str, Any], settings: Settings | None = None) -> dict[str, Any]:
    if data.get("source") not in {
        *MARKETS,
        "auto_ru",
        "avito",
        "drom",
        "encar",
        "mobile_de",
    } or not data.get("source_url"):
        return data
    if has_recent_details(data):
        return data
    details = await resolve_listing(data["source_url"], settings)
    if details.source != data["source"] or details.external_id != data["external_id"]:
        raise InvalidListing("Источник вернул другое объявление")
    incoming = details.model_dump(mode="json")
    incoming["extra"]["details_fetched_at"] = datetime.now(UTC).isoformat()
    incoming["extra"].setdefault("details_status", "loaded")
    return CarListing.model_validate(merge_listing_data(data, incoming)).model_dump(mode="json")

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import VerificationStatus
from app.repositories.models import CarListing, CarVerification, RequestListing
from app.services.enrichment import merge_listing_data


async def store_listing(
    session: AsyncSession, request_id: str, data: dict[str, Any], reasons: list[str] | None = None
) -> CarListing:
    listing = await session.scalar(
        select(CarListing).where(
            CarListing.source == data["source"], CarListing.external_id == data["external_id"]
        )
    )
    if listing is None:
        listing = CarListing(source=data["source"], external_id=data["external_id"], data=data)
        session.add(listing)
        await session.flush()
        for field in ("year", "price", "mileage_km", "engine_volume_cm3", "power_hp", "vin"):
            session.add(
                CarVerification(
                    listing_id=listing.id,
                    field=field,
                    source=data.get("source_url") or data["source"],
                    status=VerificationStatus.DEMONSTRATION
                    if data.get("demonstration")
                    else VerificationStatus.UNVERIFIED,
                )
            )
    else:
        listing.data = merge_listing_data(listing.data, data)
    link = await session.scalar(
        select(RequestListing).where(
            RequestListing.request_id == request_id, RequestListing.listing_id == listing.id
        )
    )
    if link is None:
        session.add(
            RequestListing(
                request_id=request_id,
                listing_id=listing.id,
                reasons=reasons or ["Соответствует параметрам поиска; сведения не проверены"],
            )
        )
    await session.flush()
    return listing

"""Listing links, versioned calculations and immutable proposal references."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.models import (
    CarListing,
    CommercialProposal,
    PriceCalculation,
    RequestListing,
)


class CatalogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_listing(self, listing_id: str, *, lock: bool = False) -> CarListing | None:
        query = select(CarListing).where(CarListing.id == listing_id)
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return await self.session.scalar(query)

    async def get_link(self, request_id: str, listing_id: str) -> RequestListing | None:
        return await self.session.scalar(
            select(RequestListing).where(
                RequestListing.request_id == request_id,
                RequestListing.listing_id == listing_id,
            )
        )

    async def list_linked_listings(
        self, request_id: str
    ) -> list[tuple[CarListing, RequestListing]]:
        rows = await self.session.execute(
            select(CarListing, RequestListing)
            .join(RequestListing, RequestListing.listing_id == CarListing.id)
            .where(RequestListing.request_id == request_id)
            .order_by(CarListing.id)
        )
        return [(listing, link) for listing, link in rows]

    async def get_calculation(self, calculation_id: str) -> PriceCalculation | None:
        return await self.session.get(PriceCalculation, calculation_id)

    async def get_proposal(self, proposal_id: str) -> CommercialProposal | None:
        return await self.session.get(CommercialProposal, proposal_id)

    async def next_calculation_version(self, request_id: str, listing_id: str) -> int:
        version = await self.session.scalar(
            select(func.max(PriceCalculation.version)).where(
                PriceCalculation.request_id == request_id,
                PriceCalculation.listing_id == listing_id,
            )
        )
        return (version or 0) + 1

    async def next_proposal_version(self, calculation_id: str) -> int:
        version = await self.session.scalar(
            select(func.max(CommercialProposal.version)).where(
                CommercialProposal.calculation_id == calculation_id,
            )
        )
        return (version or 0) + 1

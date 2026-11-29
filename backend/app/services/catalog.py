"""Application scenarios for listings, calculations, proposals and seller drafts."""

import asyncio
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from app.core.config import Settings
from app.domain.actors import Actor
from app.domain.commands import CalculationInput, MessageInput
from app.domain.enums import CalculationMode, ListingSort
from app.domain.errors import EntityNotFound, InvalidInput
from app.domain.listing_data import merge_listing_data
from app.domain.publication import publication_bucket, publication_sort_key
from app.domain.schemas import CarListing as ListingSchema
from app.domain.schemas import CarSearchFilters
from app.llm.messages import SellerMessageService
from app.pricing.engine import PricingEngine
from app.providers.base import ProviderUnavailable
from app.repositories.catalog import CatalogRepository
from app.repositories.models import (
    CarListing,
    CommercialProposal,
    PriceCalculation,
    RequestListing,
    SellerMessageDraft,
)
from app.services.access import AccessService
from app.services.audit import record_audit
from app.services.enrichment import enrich_listing, has_recent_details
from app.services.imports import resolve_listing
from app.services.listings import store_listing
from app.services.proposals import ProposalExporter
from app.services.requests import add_request
from app.services.serialization import serialize_entity


class CatalogService:
    def __init__(
        self,
        repository: CatalogRepository,
        access: AccessService,
        pricing: PricingEngine,
        settings: Settings,
        proposals: ProposalExporter,
        messages: SellerMessageService,
    ) -> None:
        self.repository = repository
        self.access = access
        self.pricing = pricing
        self.settings = settings
        self.proposals = proposals
        self.messages = messages

    async def get_linked_listing(
        self,
        request_id: str,
        listing_id: str,
        actor: Actor,
    ) -> tuple[CarListing, RequestListing]:
        await self.access.get_accessible_request(request_id, actor)
        link = await self.repository.get_link(request_id, listing_id)
        listing = await self.repository.get_listing(listing_id) if link else None
        if link is None or listing is None:
            raise EntityNotFound("Автомобиль не найден в заявке")
        return listing, link

    async def list_listings(
        self,
        request_id: str,
        actor: Actor,
        page: int,
        page_size: int,
        sort: ListingSort,
        source: str | None = None,
        include_details: bool = False,
    ) -> dict[str, Any]:
        request = await self.access.get_accessible_request(request_id, actor)
        results: list[dict[str, Any]] = []
        source_counts: Counter[str] = Counter()
        aliases = {"mobile": "mobile_de", "mobile.de": "mobile_de", "encor": "encar"}
        for listing, link in await self.repository.list_linked_listings(request_id):
            marketplace = aliases.get(listing.source, listing.source)
            source_counts[marketplace] += 1
            if source is not None and marketplace != aliases.get(source, source):
                continue
            results.append(
                {
                    **listing.data,
                    "id": listing.id,
                    "favorite": link.favorite,
                    "reasons": link.reasons,
                    "estimate": self._estimate(listing.data),
                }
            )
        wishes = str(request.filters.get("preferences", "")).lower().split()
        sort_listings(results, sort, wishes)
        page_rows = results[(page - 1) * page_size : page * page_size]
        if include_details and page_size == 1 and page_rows:
            row = page_rows[0]
            if (
                row["source"] == "drom"
                and row.get("source_url")
                and (not row.get("color") or not row.get("extra", {}).get("attributes"))
                and not has_recent_details(row)
            ):
                detail = await self.get_listing(
                    request_id, row["id"], actor, refresh=True, include_estimate=True
                )
                row.update(detail)
        now = datetime.now(UTC)
        publication_summary = {"recent": 0, "older": 0, "unknown": 0}
        for row in results:
            publication_summary[publication_bucket(row.get("published_at"), now=now)] += 1
        return {
            "items": page_rows,
            "total": len(results),
            "source_counts": dict(sorted(source_counts.items())),
            "page": page,
            "page_size": page_size,
            "publication_summary": publication_summary,
        }

    def _estimate(self, data: dict[str, Any]) -> dict[str, Any]:
        listing = ListingSchema.model_validate(data)
        return self.pricing.calculate(listing, mode=CalculationMode.ESTIMATE).model_dump(
            mode="json"
        )

    async def get_listing(
        self,
        request_id: str,
        listing_id: str,
        actor: Actor,
        *,
        refresh: bool = False,
        include_estimate: bool = False,
    ) -> dict[str, Any]:
        listing, link = await self.get_linked_listing(request_id, listing_id, actor)
        warning = None
        if refresh:
            try:
                enriched = await asyncio.wait_for(
                    enrich_listing(listing.data, self.settings), timeout=45
                )
            except (ProviderUnavailable, InvalidInput, ValidationError, TimeoutError):
                warning = "Подробности сайта сейчас недоступны. Показаны сохранённые сведения."
            else:
                await self.access.get_accessible_request(request_id, actor)
                current = await self.repository.get_listing(listing_id, lock=True)
                if current is None:
                    raise EntityNotFound("Автомобиль не найден в заявке")
                listing = current
                listing.data = merge_listing_data(listing.data, enriched)
                record_audit(self.repository.session, actor, "listing.details_loaded", listing.id)
                await self.repository.session.commit()
        return {
            **listing.data,
            "id": listing.id,
            "favorite": link.favorite,
            "reasons": link.reasons,
            "enrichment_warning": warning,
            **({"estimate": self._estimate(listing.data)} if include_estimate else {}),
        }

    async def toggle_favorite(
        self, request_id: str, listing_id: str, actor: Actor
    ) -> dict[str, bool]:
        await self.access.get_accessible_request(request_id, actor, lock=True)
        _, link = await self.get_linked_listing(request_id, listing_id, actor)
        link.favorite = not link.favorite
        await self.repository.session.commit()
        return {"favorite": link.favorite}

    async def calculate_price(
        self,
        request_id: str,
        listing_id: str,
        body: CalculationInput,
        actor: Actor,
    ) -> dict[str, Any]:
        await self.access.get_accessible_request(request_id, actor, lock=True)
        listing, _ = await self.get_linked_listing(request_id, listing_id, actor)
        result = self.pricing.calculate(
            ListingSchema.model_validate(listing.data),
            mode=body.mode,
            buyer_type=body.buyer_type,
            purchase_purpose=body.purchase_purpose,
        )
        result.assumptions["listing_snapshot"] = listing.data
        version = await self.repository.next_calculation_version(request_id, listing_id)
        calculation = PriceCalculation(
            request_id=request_id,
            listing_id=listing_id,
            version=version,
            data=result.model_dump(mode="json"),
        )
        session = self.repository.session
        session.add(calculation)
        await session.flush()
        record_audit(session, actor, "calculation.created", calculation.id)
        await session.commit()
        return {**calculation.data, **serialize_entity(calculation)}

    async def create_proposal(
        self,
        request_id: str,
        calculation_id: str,
        actor: Actor,
    ) -> dict[str, Any]:
        await self.access.get_accessible_request(request_id, actor, lock=True)
        calculation = await self.repository.get_calculation(calculation_id)
        if calculation is None or calculation.request_id != request_id:
            raise EntityNotFound("Расчет не найден")
        listing = await self.repository.get_listing(calculation.listing_id)
        if listing is None:
            raise EntityNotFound("Автомобиль не найден в заявке")
        version = await self.repository.next_proposal_version(calculation_id)
        proposal_id = str(uuid4())
        path = await self.proposals.export_proposal(
            proposal_id,
            listing.data,
            calculation.data,
            version,
        )
        proposal = CommercialProposal(
            id=proposal_id,
            calculation_id=calculation_id,
            request_id=request_id,
            version=version,
            path=str(path),
        )
        session = self.repository.session
        session.add(proposal)
        record_audit(session, actor, "proposal.created", proposal.id)
        await session.commit()
        return serialize_entity(proposal)

    async def get_proposal_path(self, request_id: str, proposal_id: str, actor: Actor) -> Path:
        await self.access.get_accessible_request(request_id, actor)
        proposal = await self.repository.get_proposal(proposal_id)
        if proposal is None or proposal.request_id != request_id:
            raise EntityNotFound("КП не найдено")
        root = Path(self.settings.storage_path).resolve()
        path = Path(proposal.path).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise EntityNotFound("Документ недоступен")
        return path

    async def create_seller_message(
        self,
        request_id: str,
        listing_id: str,
        body: MessageInput,
        actor: Actor,
    ) -> dict[str, Any]:
        listing, _ = await self.get_linked_listing(request_id, listing_id, actor)
        text = await self.messages.draft(listing.data, body.language)
        draft = SellerMessageDraft(
            request_id=request_id,
            listing_id=listing_id,
            language=body.language,
            text=text,
        )
        session = self.repository.session
        session.add(draft)
        await session.flush()
        record_audit(session, actor, "seller_draft.created", draft.id)
        await session.commit()
        return serialize_entity(draft)

    async def import_listing(
        self, request_id: str | None, url: str, actor: Actor
    ) -> dict[str, Any]:
        if request_id is not None:
            await self.access.get_accessible_request(request_id, actor, lock=True)
        listing = await resolve_listing(url, self.settings)
        session = self.repository.session
        if request_id is None:
            filters = CarSearchFilters(brand=listing.brand, model=listing.model)
            request = await add_request(session, filters, actor)
            request_id = request.id
        item = await store_listing(session, request_id, listing.model_dump(mode="json"))
        record_audit(session, actor, "listing.imported", item.id)
        await session.commit()
        return {**item.data, "id": item.id, "request_id": request_id}

    async def add_manual_listing(
        self,
        request_id: str,
        listing: ListingSchema,
        actor: Actor,
    ) -> dict[str, Any]:
        await self.access.get_accessible_request(request_id, actor, lock=True)
        listing_data = listing.model_dump(mode="json")
        listing_data.update(source="manual", external_id=str(uuid4()))
        item = await store_listing(
            self.repository.session,
            request_id,
            listing_data,
            ["Введено менеджером; требуется проверка характеристик"],
        )
        record_audit(self.repository.session, actor, "listing.manual", item.id)
        await self.repository.session.commit()
        return {**item.data, "id": item.id}


def sort_listings(results: list[dict[str, Any]], sort: ListingSort, wishes: list[str]) -> None:
    if sort == ListingSort.NEWEST:
        now = datetime.now(UTC)
        results.sort(
            key=lambda listing: (
                publication_sort_key(listing.get("published_at"), now=now),
                str(listing.get("id", "")),
            )
        )
    elif sort == ListingSort.YEAR:
        results.sort(key=lambda listing: -(listing.get("year") or 0))
    elif sort == ListingSort.MILEAGE:
        results.sort(
            key=lambda listing: (
                listing["mileage_km"] if listing.get("mileage_km") is not None else 10**12
            )
        )
    elif sort == ListingSort.PREFERENCES:
        results.sort(key=lambda listing: -sum(word in str(listing).lower() for word in wishes))
    else:
        results.sort(key=lambda listing: Decimal(str(listing["estimate"]["total_rub"])))

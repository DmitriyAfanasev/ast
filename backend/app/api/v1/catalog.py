"""Listing and proposal endpoints. No persistence or pricing rules belong here."""

from typing import Annotated, Any

from dishka.integrations.fastapi import DishkaRoute, FromDishka
from fastapi import APIRouter, Query, status
from fastapi.responses import FileResponse

from app.domain.actors import Actor
from app.domain.commands import CalculationInput, ImportInput, ManualInput, MessageInput
from app.domain.enums import ListingSort
from app.services.catalog import CatalogService

router = APIRouter(route_class=DishkaRoute, tags=["catalog"])


@router.get("/requests/{request_id}/listings")
async def list_listings(
    request_id: str,
    actor: FromDishka[Actor],
    service: FromDishka[CatalogService],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=30)] = 5,
    sort: ListingSort = ListingSort.NEWEST,
    source: Annotated[str | None, Query(min_length=1, max_length=50)] = None,
    include_details: bool = False,
) -> dict[str, Any]:
    return await service.list_listings(
        request_id, actor, page, page_size, sort, source, include_details
    )


@router.get("/requests/{request_id}/listings/{listing_id}")
async def get_listing(
    request_id: str,
    listing_id: str,
    actor: FromDishka[Actor],
    service: FromDishka[CatalogService],
    refresh: Annotated[bool, Query()] = False,
) -> dict[str, Any]:
    return await service.get_listing(request_id, listing_id, actor, refresh=refresh)


@router.post("/requests/{request_id}/listings/{listing_id}/favorite")
async def toggle_favorite(
    request_id: str,
    listing_id: str,
    actor: FromDishka[Actor],
    service: FromDishka[CatalogService],
) -> dict[str, bool]:
    return await service.toggle_favorite(request_id, listing_id, actor)


@router.post(
    "/requests/{request_id}/listings/{listing_id}/calculate", status_code=status.HTTP_201_CREATED
)
async def calculate_price(
    request_id: str,
    listing_id: str,
    actor: FromDishka[Actor],
    service: FromDishka[CatalogService],
    body: CalculationInput = CalculationInput(),
) -> dict[str, Any]:
    return await service.calculate_price(request_id, listing_id, body, actor)


@router.post(
    "/requests/{request_id}/calculations/{calculation_id}/proposals",
    status_code=status.HTTP_201_CREATED,
)
async def create_proposal(
    request_id: str,
    calculation_id: str,
    actor: FromDishka[Actor],
    service: FromDishka[CatalogService],
) -> dict[str, Any]:
    return await service.create_proposal(request_id, calculation_id, actor)


@router.get("/requests/{request_id}/proposals/{proposal_id}/pdf")
async def download_proposal(
    request_id: str,
    proposal_id: str,
    actor: FromDishka[Actor],
    service: FromDishka[CatalogService],
) -> FileResponse:
    path = await service.get_proposal_path(request_id, proposal_id, actor)
    return FileResponse(path, media_type="application/pdf", filename=f"AST-Auto-{proposal_id}.pdf")


@router.post(
    "/requests/{request_id}/listings/{listing_id}/seller-message",
    status_code=status.HTTP_201_CREATED,
)
async def create_seller_message(
    request_id: str,
    listing_id: str,
    body: MessageInput,
    actor: FromDishka[Actor],
    service: FromDishka[CatalogService],
) -> dict[str, Any]:
    return await service.create_seller_message(request_id, listing_id, body, actor)


@router.post("/import", status_code=status.HTTP_201_CREATED)
async def import_new_request(
    body: ImportInput, actor: FromDishka[Actor], service: FromDishka[CatalogService]
) -> dict[str, Any]:
    return await service.import_listing(None, body.url, actor)


@router.post("/requests/{request_id}/import", status_code=status.HTTP_201_CREATED)
async def import_listing(
    request_id: str,
    body: ImportInput,
    actor: FromDishka[Actor],
    service: FromDishka[CatalogService],
) -> dict[str, Any]:
    return await service.import_listing(request_id, body.url, actor)


@router.post("/requests/{request_id}/manual", status_code=status.HTTP_201_CREATED)
async def add_manual_listing(
    request_id: str,
    body: ManualInput,
    actor: FromDishka[Actor],
    service: FromDishka[CatalogService],
) -> dict[str, Any]:
    return await service.add_manual_listing(request_id, body.listing, actor)

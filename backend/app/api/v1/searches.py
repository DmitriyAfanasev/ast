"""Search submission and retry endpoints."""

from typing import Any

from dishka.integrations.fastapi import DishkaRoute, FromDishka
from fastapi import APIRouter, status

from app.domain.actors import Actor
from app.services.searches import SearchService

router = APIRouter(route_class=DishkaRoute, tags=["search"])


@router.post("/requests/{request_id}/search", status_code=status.HTTP_202_ACCEPTED)
async def start_search(
    request_id: str,
    actor: FromDishka[Actor],
    service: FromDishka[SearchService],
) -> dict[str, Any]:
    return await service.start_search(request_id, actor)


@router.post("/requests/{request_id}/retry", status_code=status.HTTP_202_ACCEPTED)
async def retry_search(
    request_id: str,
    actor: FromDishka[Actor],
    service: FromDishka[SearchService],
) -> dict[str, int]:
    return await service.retry_search(request_id, actor)

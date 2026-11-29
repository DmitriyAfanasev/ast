"""Request transport contracts; mutations delegate to application services."""

from typing import Any

from dishka.integrations.fastapi import DishkaRoute, FromDishka
from fastapi import APIRouter, status

from app.domain.actors import Actor
from app.domain.commands import CreateRequest, UpdateRequest
from app.services.requests import RequestService

router = APIRouter(route_class=DishkaRoute, tags=["requests"])


@router.post("/requests", status_code=status.HTTP_201_CREATED)
async def create_request(
    body: CreateRequest,
    actor: FromDishka[Actor],
    service: FromDishka[RequestService],
) -> dict[str, Any]:
    return await service.create_request(body, actor)


@router.get("/requests")
async def list_requests(
    actor: FromDishka[Actor],
    service: FromDishka[RequestService],
) -> list[dict[str, Any]]:
    return await service.list_requests(actor)


@router.get("/requests/{request_id}")
async def get_request(
    request_id: str,
    actor: FromDishka[Actor],
    service: FromDishka[RequestService],
) -> dict[str, Any]:
    return await service.get_request(request_id, actor)


@router.patch("/requests/{request_id}")
async def update_request(
    request_id: str,
    body: UpdateRequest,
    actor: FromDishka[Actor],
    service: FromDishka[RequestService],
) -> dict[str, Any]:
    return await service.update_request(request_id, body, actor)

"""Employee access endpoints; authorization rules live in UserService."""

from typing import Any

from dishka.integrations.fastapi import DishkaRoute, FromDishka
from fastapi import APIRouter, status

from app.domain.actors import Actor
from app.domain.commands import UserInput, UserUpdate
from app.services.users import UserService

router = APIRouter(route_class=DishkaRoute, tags=["users"])


@router.get("/me")
async def get_profile(actor: FromDishka[Actor], service: FromDishka[UserService]) -> dict[str, Any]:
    return await service.get_profile(actor)


@router.get("/users")
async def list_users(
    actor: FromDishka[Actor], service: FromDishka[UserService]
) -> list[dict[str, Any]]:
    return await service.list_users(actor)


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_user(
    body: UserInput,
    actor: FromDishka[Actor],
    service: FromDishka[UserService],
) -> dict[str, Any]:
    return await service.create_user(body, actor)


@router.patch("/users/{user_id}")
async def update_user(
    user_id: str,
    body: UserUpdate,
    actor: FromDishka[Actor],
    service: FromDishka[UserService],
) -> dict[str, Any]:
    return await service.update_user(user_id, body, actor)

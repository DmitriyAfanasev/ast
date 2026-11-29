"""Compose the v1 feature routers under the version boundary."""

from fastapi import APIRouter

from app.api.v1.catalog import router as catalog_router
from app.api.v1.requests import router as requests_router
from app.api.v1.searches import router as searches_router
from app.api.v1.users import router as users_router

router = APIRouter(prefix="/v1")
router.include_router(users_router)
router.include_router(requests_router)
router.include_router(searches_router)
router.include_router(catalog_router)

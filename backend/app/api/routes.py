"""Register public API versions under a common HTTP prefix."""

from fastapi import APIRouter

from app.api.v1.routes import router as v1_router

router = APIRouter(prefix="/api")
router.include_router(v1_router)

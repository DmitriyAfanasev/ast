"""FastAPI application factory and resource lifecycle."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import structlog
from dishka import AsyncContainer
from dishka.integrations.fastapi import setup_dishka
from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.errors import ERROR_STATUS_CODES, handle_application_error
from app.api.routes import router
from app.core.config import Settings, get_settings
from app.core.container import create_container
from app.core.db import create_database_engine, create_session_factory
from app.core.middleware import rate_limit_and_log
from app.services.health import check_readiness


async def get_health(request: Request) -> dict[str, Any]:
    return {
        "status": "ok",
        "listing_providers": request.app.state.settings.enabled_providers.split(","),
        "pricing_mode": "demonstration",
    }


async def get_readiness(request: Request) -> JSONResponse:
    ready = await check_readiness(request.app.state.sessions, request.app.state.redis)
    return JSONResponse(
        {"status": "ready" if ready else "unavailable"},
        status_code=status.HTTP_200_OK if ready else status.HTTP_503_SERVICE_UNAVAILABLE,
    )


def create_app(
    settings: Settings | None = None,
    *,
    container: AsyncContainer | None = None,
    sessions: async_sessionmaker[AsyncSession] | None = None,
) -> FastAPI:
    """Compose isolated applications; tests can supply their own scoped container."""
    settings = settings or get_settings()
    engine = None
    if sessions is None:
        engine = create_database_engine(settings)
        session_factory = create_session_factory(engine)
    else:
        session_factory = sessions
    dependencies = container or create_container(settings, session_factory)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        if len(settings.api_key) < 24:
            raise RuntimeError("API_KEY должен содержать не менее 24 символов")
        application.state.redis = Redis.from_url(settings.redis_url, decode_responses=True)
        try:
            yield
        finally:
            await dependencies.close()
            await application.state.redis.aclose()
            if engine is not None:
                await engine.dispose()

    structlog.configure(
        processors=[
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ]
    )
    application = FastAPI(title="AST Auto", version="0.1.0", lifespan=lifespan)
    application.state.settings = settings
    application.state.sessions = session_factory
    application.include_router(router)
    application.add_api_route("/health", get_health, methods=["GET"])
    application.add_api_route("/ready", get_readiness, methods=["GET"])
    for error_type in ERROR_STATUS_CODES:
        application.add_exception_handler(error_type, handle_application_error)
    application.middleware("http")(rate_limit_and_log)
    setup_dishka(container=dependencies, app=application)
    return application


app = create_app()

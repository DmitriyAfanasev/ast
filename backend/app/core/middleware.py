"""Request throttling and metadata-only HTTP logging."""

import hashlib
import time

import structlog
from fastapi import Request, Response, status
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from starlette.middleware.base import RequestResponseEndpoint

log = structlog.get_logger()


async def rate_limit_and_log(request: Request, call_next: RequestResponseEndpoint) -> Response:
    start = time.monotonic()
    if request.url.path not in {"/health", "/ready"}:
        identity = request.headers.get(
            "x-telegram-id",
            request.client.host if request.client else "unknown",
        )
        digest = hashlib.sha256(identity.encode()).hexdigest()[:24]
        try:
            redis = request.app.state.redis
            bucket = f"api-rate:{digest}:{int(time.time()) // 60}"
            count = await redis.incr(bucket)
            if count == 1:
                await redis.expire(bucket, 65)
            if count > 120:
                return JSONResponse(
                    {"detail": "Слишком много запросов, повторите через минуту"},
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                )
        except (RedisError, OSError):
            return JSONResponse(
                {"detail": "Сервис ограничений временно недоступен"},
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
    response = await call_next(request)
    log.info(
        "http_request",
        method=request.method,
        status=response.status_code,
        duration_ms=round((time.monotonic() - start) * 1000),
    )
    return response

"""Translate expected application errors to stable HTTP responses."""

from fastapi import Request, status
from fastapi.responses import JSONResponse

from app.domain.errors import (
    AccessDenied,
    AuthenticationFailed,
    EntityNotFound,
    InvalidInput,
    QueueUnavailable,
    StateConflict,
)
from app.providers.base import ProviderUnavailable

ERROR_STATUS_CODES: dict[type[Exception], int] = {
    AuthenticationFailed: status.HTTP_401_UNAUTHORIZED,
    AccessDenied: status.HTTP_403_FORBIDDEN,
    EntityNotFound: status.HTTP_404_NOT_FOUND,
    StateConflict: status.HTTP_409_CONFLICT,
    InvalidInput: status.HTTP_422_UNPROCESSABLE_ENTITY,
    QueueUnavailable: status.HTTP_503_SERVICE_UNAVAILABLE,
    ProviderUnavailable: status.HTTP_422_UNPROCESSABLE_ENTITY,
}


async def handle_application_error(request: Request, error: Exception) -> JSONResponse:
    status_code = next(
        code for error_type, code in ERROR_STATUS_CODES.items() if isinstance(error, error_type)
    )
    return JSONResponse({"detail": str(error)}, status_code=status_code)

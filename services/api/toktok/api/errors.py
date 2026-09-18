"""Domain error -> HTTP response, in exactly one place.

Services raise ``TokTokError`` subclasses and never build a response
themselves, so the error body has one shape across every endpoint and the
clients only need one error type.
"""

from __future__ import annotations

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from toktok.core.errors import (
    AuthenticationError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ProviderError,
    RateLimitedError,
    TokTokError,
    ValidationError,
)
from toktok.logging import get_logger

log = get_logger(__name__)

_STATUS_BY_ERROR: dict[type[TokTokError], int] = {
    AuthenticationError: status.HTTP_401_UNAUTHORIZED,
    PermissionDeniedError: status.HTTP_403_FORBIDDEN,
    NotFoundError: status.HTTP_404_NOT_FOUND,
    ConflictError: status.HTTP_409_CONFLICT,
    ValidationError: status.HTTP_422_UNPROCESSABLE_CONTENT,
    RateLimitedError: status.HTTP_429_TOO_MANY_REQUESTS,
    ProviderError: status.HTTP_502_BAD_GATEWAY,
}


class ErrorBody(BaseModel):
    """The one error shape every endpoint returns."""

    code: str
    message: str


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(TokTokError)
    async def handle_domain_error(_: Request, exc: TokTokError) -> JSONResponse:
        status_code = _STATUS_BY_ERROR.get(type(exc), status.HTTP_400_BAD_REQUEST)
        if status_code >= 500:
            log.error("domain.error", code=exc.code, message=exc.message, **exc.context)
        return JSONResponse(
            status_code=status_code,
            content=ErrorBody(code=exc.code, message=exc.message).model_dump(),
        )

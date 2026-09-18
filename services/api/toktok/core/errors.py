"""Domain errors.

Deliberately free of any HTTP or FastAPI import: ``core`` is the layer that
has to stay portable. The API translates these into responses in one place
(``toktok.api.exception_handlers``), so a service never builds an HTTP
response itself.
"""

from __future__ import annotations


class TokTokError(Exception):
    """Base class for every expected domain failure."""

    code: str = "error"
    message: str = "Something went wrong."

    def __init__(self, message: str | None = None, **context: object) -> None:
        self.message = message or self.message
        self.context = context
        super().__init__(self.message)


class NotFoundError(TokTokError):
    code = "not_found"
    message = "That resource does not exist."


class PermissionDeniedError(TokTokError):
    code = "permission_denied"
    message = "You do not have access to that."


class ValidationError(TokTokError):
    code = "validation_error"
    message = "That request was not valid."


class ConflictError(TokTokError):
    code = "conflict"
    message = "That conflicts with the current state."


class AuthenticationError(TokTokError):
    code = "authentication_error"
    message = "Sign in to continue."


class RateLimitedError(TokTokError):
    code = "rate_limited"
    message = "Too many requests. Try again shortly."


class ProviderError(TokTokError):
    """An external provider (ASR, LLM, TTS, push) failed."""

    code = "provider_error"
    message = "An upstream service is unavailable."

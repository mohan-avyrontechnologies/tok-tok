"""Redis-backed rate limiting.

A fixed window rather than a token bucket: the failure mode of a fixed window
is allowing up to 2x the limit across a boundary, which is acceptable for
"slow down credential stuffing" and costs one round trip instead of a Lua
script. Revisit if a limit ever needs to be precise.

Limits live in Redis rather than in process memory so they hold across every
API pod, which is the whole reason they are worth having.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

from toktok.core.errors import RateLimitedError
from toktok.logging import get_logger

log = get_logger(__name__)


def client_fingerprint(request: Request) -> str:
    """Best available identifier for an unauthenticated caller.

    Behind a proxy this must come from a trusted forwarding header; direct
    connections fall back to the socket address. Deployment decides which,
    so the header is only honoured when the app is configured to trust it.
    """
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded and getattr(request.app.state, "trust_proxy_headers", False):
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@dataclass(frozen=True, slots=True)
class RateLimit:
    """Dependency factory. ``RateLimit(scope="auth:login", limit=10, window=300)``."""

    scope: str
    limit: int
    window_seconds: int

    async def __call__(self, request: Request) -> None:
        redis = getattr(request.app.state, "redis", None)
        if redis is None:  # pragma: no cover - only when misconfigured
            return

        key = f"ratelimit:{self.scope}:{client_fingerprint(request)}"

        # INCR then EXPIRE on first hit. Pipelined so it is a single round trip.
        async with redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.ttl(key)
            count, ttl = await pipe.execute()

        if ttl < 0:
            await redis.expire(key, self.window_seconds)
            ttl = self.window_seconds

        if count > self.limit:
            log.warning("ratelimit.exceeded", scope=self.scope, count=count)
            raise RateLimitedError(f"Too many attempts. Try again in {max(1, int(ttl))} seconds.")


# Deliberately generous enough not to obstruct a person who has forgotten
# which password they used, and tight enough to make automated guessing
# pointless.
login_rate_limit = RateLimit(scope="auth:login", limit=10, window_seconds=300)
register_rate_limit = RateLimit(scope="auth:register", limit=5, window_seconds=3600)
refresh_rate_limit = RateLimit(scope="auth:refresh", limit=60, window_seconds=300)

# Speech recognition is a paid call against an external engine, and the audio
# arrives on the request rather than through a presigned upload. A person
# routing messages by voice speaks a few times a minute; a loop does not.
transcribe_rate_limit = RateLimit(scope="ai:transcribe", limit=30, window_seconds=300)

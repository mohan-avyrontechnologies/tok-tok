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

from toktok.api.deps import CurrentUserId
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
        await _consume(
            request,
            key=f"ratelimit:{self.scope}:{client_fingerprint(request)}",
            scope=self.scope,
            limit=self.limit,
            window_seconds=self.window_seconds,
        )


async def _consume(
    request: Request, *, key: str, scope: str, limit: int, window_seconds: int
) -> None:
    """Count one hit against a window, and refuse once it is spent.

    Shared by both limiters, which differ only in what they key on. Extracted
    when the second one arrived rather than copied, so a fix to the window
    arithmetic cannot land in one and miss the other.
    """
    redis = getattr(request.app.state, "redis", None)
    if redis is None:  # pragma: no cover - only when misconfigured
        return

    # INCR then EXPIRE on first hit. Pipelined so it is a single round trip.
    async with redis.pipeline(transaction=True) as pipe:
        pipe.incr(key)
        pipe.ttl(key)
        count, ttl = await pipe.execute()

    if ttl < 0:
        await redis.expire(key, window_seconds)
        ttl = window_seconds

    if count > limit:
        log.warning("ratelimit.exceeded", scope=scope, count=count)
        raise RateLimitedError(f"Too many attempts. Try again in {max(1, int(ttl))} seconds.")


# Deliberately generous enough not to obstruct a person who has forgotten
# which password they used, and tight enough to make automated guessing
# pointless.
login_rate_limit = RateLimit(scope="auth:login", limit=10, window_seconds=300)
register_rate_limit = RateLimit(scope="auth:register", limit=5, window_seconds=3600)
refresh_rate_limit = RateLimit(scope="auth:refresh", limit=60, window_seconds=300)


@dataclass(frozen=True, slots=True)
class UserRateLimit:
    """A limit keyed on the account rather than the address.

    Every endpoint below requires a token, which makes the caller's identity
    the right key and the IP the wrong one. Two reasons, and the first matters
    most in the market this is built for: households and offices across India
    routinely share one public address through NAT, so an IP-keyed limit on a
    paid endpoint would throttle a whole building because one person was busy.

    The second is that an IP is not the thing being protected. These limits
    exist because each request spends money at a vendor — a Gemini call, a
    Sarvam synthesis, an object in storage — and the spending is attributable
    to an account. A key that follows the account cannot be shed by changing
    networks either, which is the one evasion an IP key invites.

    Unauthenticated endpoints keep `RateLimit`: there is no identity to key on
    before a token exists, and an address is the only thing a login attempt
    has.
    """

    scope: str
    limit: int
    window_seconds: int

    async def __call__(self, request: Request, user_id: CurrentUserId) -> None:
        await _consume(
            request,
            key=f"ratelimit:{self.scope}:user:{user_id}",
            scope=self.scope,
            limit=self.limit,
            window_seconds=self.window_seconds,
        )


# Speech recognition is a paid call against an external engine, and the audio
# arrives on the request rather than through a presigned upload. A person
# routing messages by voice speaks a few times a minute; a loop does not.
transcribe_rate_limit = RateLimit(scope="ai:transcribe", limit=30, window_seconds=300)

# ---------------------------------------------------------------------------
# Paid endpoints
# ---------------------------------------------------------------------------
# Everything below spends money per call at Gemini, Sarvam or object storage,
# and until now only `ai:transcribe` was limited at all. Nothing here is a
# security boundary — every one needs a valid token — but one careless client
# in a retry loop, or one compromised account, could spend without a ceiling.
#
# The numbers are set from what the feature is for rather than from a round
# figure. Each is well above a person using Tok-Tok as intended and well below
# what a loop achieves in a minute, which is the only line that matters.

# Working out who a spoken message is for: a Gemini call plus the resolver.
# Voice routing is a deliberate act with a confirmation step, so a person does
# it a handful of times in a sitting.
route_rate_limit = UserRateLimit(scope="ai:route", limit=40, window_seconds=300)

# Translating a message, and reading one aloud. Both are per-message, per-
# reader, and triggered by tapping a word on a bubble — so a reader working
# through an unfamiliar thread might do it many times in a row, which is why
# these are the loosest of the set. Speak is the dearer of the two: it
# synthesises audio and stores the result.
translate_rate_limit = UserRateLimit(scope="ai:translate", limit=120, window_seconds=300)
speak_rate_limit = UserRateLimit(scope="ai:speak", limit=60, window_seconds=300)

# Indexing a document reads it with a vision model and embeds every chunk, so
# it is the most expensive single request in the product. Uploading a dozen
# files in five minutes is a person organising their work; a hundred is not.
document_upload_rate_limit = UserRateLimit(scope="documents:upload", limit=12, window_seconds=300)

# Asking a document a question: an embedding plus a grounded completion.
document_ask_rate_limit = UserRateLimit(scope="documents:ask", limit=60, window_seconds=300)

# Starting a recording: a storage ticket, and nothing spent at a vendor yet.
# Limited anyway because an unattached upload still occupies storage, and
# because this is the one endpoint that hands out somewhere to put 25 MB.
recording_start_rate_limit = UserRateLimit(scope="recordings:start", limit=30, window_seconds=600)

# Attaching the audio, which is what queues the reading — an ASR pass over the
# whole clip and then an LLM summary. The dearest single operation in the
# product, and it was the one left unlimited while its own retry was capped,
# which is backwards: the retry exists because the first pass failed.
recording_ingest_rate_limit = UserRateLimit(scope="recordings:ingest", limit=20, window_seconds=600)

# Re-reading a recording that already has a transcript, or translating one.
# Both re-run the expensive part on demand, and neither is something anybody
# does repeatedly on purpose — a retry is for when the first attempt failed.
recording_rework_rate_limit = UserRateLimit(scope="recordings:rework", limit=20, window_seconds=600)

# An upload ticket is permission to put an object in storage, up to 50 MB for a
# document. The bytes never touch the API, so nothing else in the request path
# would notice a client minting tickets in a loop — and every one that gets
# used costs storage. Generous because sending a few pictures in a conversation
# is ordinary.
upload_ticket_rate_limit = UserRateLimit(scope="media:ticket", limit=60, window_seconds=300)

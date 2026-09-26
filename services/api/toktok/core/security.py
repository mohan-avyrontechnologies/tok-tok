"""Password hashing and JWT minting.

Pure functions taking explicit arguments — no settings import, no request
context — so they are unit-testable in isolation and reusable anywhere.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import secrets
from dataclasses import dataclass
from typing import Any, Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from toktok.core.errors import AuthenticationError

TokenType = Literal["access", "refresh"]

# Argon2id at OWASP's documented minimum, not the library's default.
#
# The default is m=64MiB, t=3, p=4, and the parallelism is the part that
# hurts: this runs on an instance with a tenth of a CPU, so asking for four
# threads buys contention and no throughput. Measured on production, a single
# verify took ~1450ms and login as a whole took 1600ms — the database half of
# that request was 110ms.
#
# m=19MiB, t=2, p=1 is one of the configurations OWASP names for Argon2id, so
# this is a sanctioned setting rather than a corner cut. It measured ~590ms on
# the same instance. Anything below that floor would not be worth the speed.
#
# Existing hashes keep working and upgrade themselves: `needs_rehash` already
# reports a stored hash made with different parameters, and the login path
# rehashes on the next successful sign-in. Nobody is logged out.
_hasher = PasswordHasher(time_cost=2, memory_cost=19_456, parallelism=1)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False
    return True


def needs_rehash(password_hash: str) -> bool:
    """True when the stored hash used weaker parameters than we now use."""
    return _hasher.check_needs_rehash(password_hash)


def new_refresh_token_value() -> str:
    """Opaque high-entropy value. Stored hashed, handed out once."""
    return secrets.token_urlsafe(48)


def hash_refresh_token(value: str) -> str:
    """Hash a refresh token for storage.

    SHA-256 rather than Argon2 on purpose. Argon2 is slow by design because
    passwords are low-entropy and guessable; a 384-bit random token is not,
    so there is nothing to brute-force and the cost would buy no security.
    It would, however, be paid on every token refresh by every client.

    The database still never holds a usable token: a leaked table yields
    hashes, and a hash cannot be presented to the refresh endpoint.
    """
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def constant_time_equals(left: str, right: str) -> bool:
    """Compare two secrets without leaking their similarity through timing."""
    return secrets.compare_digest(left, right)


@dataclass(frozen=True, slots=True)
class TokenClaims:
    subject: str
    token_type: TokenType
    jti: str
    issued_at: dt.datetime
    expires_at: dt.datetime


def create_token(
    *,
    subject: str,
    token_type: TokenType,
    secret: str,
    algorithm: str,
    ttl_seconds: int,
    jti: str,
    extra_claims: dict[str, Any] | None = None,
    now: dt.datetime | None = None,
) -> str:
    issued_at = now or dt.datetime.now(dt.UTC)
    expires_at = issued_at + dt.timedelta(seconds=ttl_seconds)
    payload: dict[str, Any] = {
        "sub": subject,
        "typ": token_type,
        "jti": jti,
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
        **(extra_claims or {}),
    }
    return jwt.encode(payload, secret, algorithm=algorithm)


def decode_token(
    token: str,
    *,
    secret: str,
    algorithm: str,
    expected_type: TokenType | None = None,
) -> TokenClaims:
    """Decode and validate a token.

    Raises ``AuthenticationError`` for anything wrong — expiry, signature,
    or a refresh token presented where an access token was required. That
    last check is what stops a stolen refresh token being used as a bearer.
    """
    try:
        payload = jwt.decode(token, secret, algorithms=[algorithm])
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("That session has expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthenticationError("That token is not valid.") from exc

    token_type = payload.get("typ")
    if token_type not in ("access", "refresh"):
        raise AuthenticationError("That token is not valid.")
    if expected_type is not None and token_type != expected_type:
        raise AuthenticationError("That token is not valid for this request.")

    return TokenClaims(
        subject=str(payload["sub"]),
        token_type=token_type,
        jti=str(payload.get("jti", "")),
        issued_at=dt.datetime.fromtimestamp(payload["iat"], tz=dt.UTC),
        expires_at=dt.datetime.fromtimestamp(payload["exp"], tz=dt.UTC),
    )

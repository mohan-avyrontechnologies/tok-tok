"""Identifier generation.

ULIDs everywhere: lexicographically sortable by creation time, 26 chars, and
safe for a client to mint before the server has seen the message. That last
property is what makes optimistic sending and idempotent retry work.
"""

from __future__ import annotations

from ulid import ULID

ID_LENGTH = 26


def new_id() -> str:
    """Mint a new ULID as a 26-character string."""
    return str(ULID())


def is_valid_id(value: str) -> bool:
    """True if ``value`` is a well-formed ULID.

    Used to validate client-generated message ids before they reach the
    database, so a malformed id is a 422 rather than a constraint error.
    """
    if len(value) != ID_LENGTH:
        return False
    try:
        ULID.from_str(value)
    except (ValueError, TypeError):
        return False
    return True

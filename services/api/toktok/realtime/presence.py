"""Presence, in Redis.

Deliberately not in Postgres. Presence changes every time anyone opens a tab,
switches network, or locks their phone; writing that to the relational store
at chat frequency is the first thing that would fall over.

A user is online while at least one socket is registered for them. Each
connection is a member of a per-user set, and the set carries a TTL so a pod
that dies without running its disconnect handlers cannot leave someone shown
as online forever — the entry simply expires.
"""

from __future__ import annotations

import datetime as dt
from typing import Literal

from redis.asyncio import Redis

PresenceStatus = Literal["online", "away", "offline"]

# Longer than the socket heartbeat, short enough that a crashed pod's ghosts
# clear within a couple of minutes.
PRESENCE_TTL_SECONDS = 120


def _sockets_key(user_id: str) -> str:
    return f"presence:sockets:{user_id}"


def _last_seen_key(user_id: str) -> str:
    return f"presence:last_seen:{user_id}"


async def register(redis: Redis, user_id: str, sid: str) -> bool:
    """Record a connection. Returns True if the user just came online."""
    key = _sockets_key(user_id)
    async with redis.pipeline(transaction=True) as pipe:
        pipe.scard(key)
        pipe.sadd(key, sid)
        pipe.expire(key, PRESENCE_TTL_SECONDS)
        before, _, _ = await pipe.execute()
    return int(before) == 0


async def unregister(redis: Redis, user_id: str, sid: str) -> bool:
    """Drop a connection. Returns True if the user just went offline."""
    key = _sockets_key(user_id)
    async with redis.pipeline(transaction=True) as pipe:
        pipe.srem(key, sid)
        pipe.scard(key)
        _, remaining = await pipe.execute()

    if int(remaining) == 0:
        await touch_last_seen(redis, user_id)
        return True
    return False


async def heartbeat(redis: Redis, user_id: str) -> None:
    """Push the TTL out. Called on any socket activity."""
    await redis.expire(_sockets_key(user_id), PRESENCE_TTL_SECONDS)


async def touch_last_seen(redis: Redis, user_id: str) -> None:
    await redis.set(
        _last_seen_key(user_id),
        dt.datetime.now(dt.UTC).isoformat(),
        # Kept far longer than presence itself: "last seen three days ago" is
        # still useful, "online" three days later is a lie.
        ex=60 * 60 * 24 * 30,
    )


async def is_online(redis: Redis, user_id: str) -> bool:
    # redis-py types scard as sync-or-async; on an asyncio client it is
    # always awaitable.
    count = await redis.scard(_sockets_key(user_id))  # type: ignore[misc]
    return bool(count)


async def last_seen(redis: Redis, user_id: str) -> dt.datetime | None:
    raw = await redis.get(_last_seen_key(user_id))
    if not raw:
        return None
    try:
        return dt.datetime.fromisoformat(raw)
    except ValueError:  # pragma: no cover - only if something else wrote the key
        return None


async def snapshot(redis: Redis, user_ids: list[str]) -> dict[str, PresenceStatus]:
    """Presence for several people in one round trip.

    Opening the conversation list asks about everyone at once; doing that one
    SCARD at a time would be a request per contact.
    """
    if not user_ids:
        return {}
    async with redis.pipeline(transaction=False) as pipe:
        for user_id in user_ids:
            pipe.scard(_sockets_key(user_id))
        counts = await pipe.execute()
    return {
        user_id: ("online" if int(count) else "offline")
        for user_id, count in zip(user_ids, counts, strict=True)
    }

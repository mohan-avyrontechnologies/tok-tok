"""Letting the worker speak to open sockets.

The Socket.IO server lives in the API process and the worker is a different
process, often a different machine. They share one thing — Redis — and
`create_sio` already backs the server with `AsyncRedisManager`, which is
exactly the arrangement that makes this possible: a *write-only* manager
publishes to the same Redis channel the server is listening on, and the
message reaches every connected client without the worker holding a single
connection.

Nothing here can receive. `write_only=True` is not an optimisation, it is
the correctness condition: a manager that also listened would consume
events meant for the API's own server and they would vanish.

## Why the worker needs this at all

Classification happens after delivery, on purpose — the message is
committed and already out over the socket before a model sees it. So the
category, and the announcement built from it, arrive a second or two late
and have no way back to a client that is already holding the message.
Without this they would only ever reach somebody offline, by push, and a
person with the app open would be the one group who never heard anything.

Everything is best-effort and swallows its failures. An announcement that
did not reach a socket is a log line; it is not worth failing a job whose
retry would send the push a second time.
"""

from __future__ import annotations

from typing import Any

import socketio

from toktok.config import get_settings
from toktok.logging import get_logger
from toktok.realtime.broadcast import conversation_room, user_room

log = get_logger(__name__)

_manager: socketio.AsyncRedisManager | None = None


def _emitter() -> socketio.AsyncRedisManager:
    """One manager for the life of the process.

    Built lazily rather than at import: the worker imports its tasks before
    settings are necessarily loaded, and a module-level connection would
    make importing this file a side effect.
    """
    global _manager
    if _manager is None:
        _manager = socketio.AsyncRedisManager(get_settings().redis_url, write_only=True)
    return _manager


async def to_conversation(event: str, payload: dict[str, Any], *, conversation_id: str) -> None:
    """Tell everyone looking at this conversation."""
    try:
        await _emitter().emit(event, payload, room=conversation_room(conversation_id))
    except Exception as exc:
        log.info("emit.failed", socket_event=event, error=type(exc).__name__)


async def to_user(event: str, payload: dict[str, Any], *, user_id: str) -> None:
    """Tell one person, on whichever devices they have open.

    A user room rather than a conversation room, because what is being sent
    has their name in it and is in their language. The same event to the
    conversation would say the wrong name to eight people and tell the room
    who was addressed.
    """
    try:
        await _emitter().emit(event, payload, room=user_room(user_id))
    except Exception as exc:
        log.info("emit.failed", socket_event=event, error=type(exc).__name__)

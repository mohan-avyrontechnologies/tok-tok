"""Socket.IO server.

Mounted onto the same ASGI application as the REST routes, so a socket
connection authenticates through the same JWT code path as an HTTP request —
there is no second notion of "who is this".

The Redis manager is what lets us run several API pods: an emit from any pod
reaches clients connected to any other.
"""

from __future__ import annotations

from typing import Any

import socketio

from toktok.config import Settings
from toktok.core.errors import AuthenticationError
from toktok.core.security import decode_token
from toktok.logging import get_logger
from toktok.realtime.events import ServerEvent

log = get_logger(__name__)

SOCKETIO_PATH = "/ws/socket.io"


def create_sio(settings: Settings) -> socketio.AsyncServer:
    sio = socketio.AsyncServer(
        async_mode="asgi",
        client_manager=socketio.AsyncRedisManager(settings.redis_url),
        cors_allowed_origins=settings.cors_origins,
        logger=settings.debug,
        engineio_logger=False,
    )

    @sio.event
    async def connect(sid: str, environ: dict[str, Any], auth: dict[str, Any] | None) -> None:
        """Authenticate on connect, or refuse the connection.

        The token arrives in the Socket.IO auth payload rather than a header,
        because browsers cannot set headers on a WebSocket handshake.
        """
        token = (auth or {}).get("token")
        if not token:
            raise socketio.exceptions.ConnectionRefusedError("Sign in to connect.")

        try:
            claims = decode_token(
                token,
                secret=settings.jwt_secret,
                algorithm=settings.jwt_algorithm,
                expected_type="access",
            )
        except AuthenticationError as exc:
            raise socketio.exceptions.ConnectionRefusedError(exc.message) from exc

        user_id = claims.subject
        await sio.save_session(sid, {"user_id": user_id})
        # Personal room: lets us push to a user across all their devices.
        await sio.enter_room(sid, f"user:{user_id}")
        log.info("socket.connected", sid=sid, user_id=user_id)

        # Conversation rooms are joined in P2, once membership exists.

    @sio.event
    async def disconnect(sid: str) -> None:
        session = await sio.get_session(sid)
        log.info("socket.disconnected", sid=sid, user_id=session.get("user_id"))

    return sio


async def emit_to_user(
    sio: socketio.AsyncServer, user_id: str, event: ServerEvent, payload: dict[str, Any]
) -> None:
    await sio.emit(event.value, payload, room=f"user:{user_id}")


async def emit_to_conversation(
    sio: socketio.AsyncServer,
    conversation_id: str,
    event: ServerEvent,
    payload: dict[str, Any],
    *,
    skip_sid: str | None = None,
) -> None:
    await sio.emit(event.value, payload, room=f"conversation:{conversation_id}", skip_sid=skip_sid)

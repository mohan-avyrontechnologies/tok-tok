"""Socket.IO gateway.

Mounted onto the same ASGI application as the REST routes, so a socket
connection authenticates through the same JWT code path as an HTTP request —
there is no second notion of "who is this". Every handler re-checks
conversation membership through ``ConversationService``, the same object the
HTTP routes use, so there is no second notion of "may they" either.

The Redis manager is what lets us run several API pods: an emit from any pod
reaches clients connected to any other.
"""

from __future__ import annotations

from typing import Any

import socketio
from pydantic import ValidationError as PydanticValidationError
from redis.asyncio import Redis

from toktok.config import Settings
from toktok.core.errors import TokTokError
from toktok.core.ids import is_valid_id
from toktok.core.security import decode_token
from toktok.db.session import session_scope
from toktok.jobs import after_message_sent
from toktok.logging import get_logger
from toktok.modules.conversations.service import ConversationService
from toktok.modules.media.service import MediaService
from toktok.modules.messages.schemas import AttachmentRef, VoiceNoteInput
from toktok.modules.messages.service import MessageService
from toktok.providers.registry import get_storage_provider
from toktok.realtime import presence
from toktok.realtime.broadcast import (
    broadcast_message_new,
    broadcast_presence,
    broadcast_receipt,
    broadcast_typing,
    conversation_room,
    user_room,
)
from toktok.realtime.events import ClientEvent

log = get_logger(__name__)

SOCKETIO_PATH = "/ws/socket.io"

# The presence client is process-wide, like the database engine, so shutdown
# has something to close. Without this it leaks a connection per process and
# the event loop tears down with it still open.
_presence_redis: Redis | None = None


async def close_presence_redis() -> None:
    global _presence_redis
    if _presence_redis is not None:
        await _presence_redis.aclose()
        _presence_redis = None


def realtime_allowed_origins(settings: Settings) -> str | list[str]:
    """Which origins may open a socket.

    Socket.IO keeps its own allowlist, separate from the REST middleware.
    Missing that is a nasty failure to debug: REST keeps working while
    realtime goes quietly offline, and the only evidence is one line in the
    server log.

    Any origin is accepted, and that is a deliberate reversal of what this
    function used to do. The strict production allowlist locked the phone out
    of realtime entirely, in precisely the way the paragraph above warns
    about: REST kept working, the chat list loaded, and the socket sat at
    "Offline" forever while the server logged

        "WebSocket /ws/socket.io/?EIO=4&transport=websocket" 403

    every few seconds. React Native's WebSocket sets ``Origin`` to the origin
    of the URL it is connecting to — the API's own — which is the one value
    nobody thinks to put in a list of *web* origins. It was rejected at the
    handshake, before the authentication handler ever ran, so nothing in the
    application could see or report it.

    Dropping the check costs nothing real, because an origin allowlist buys
    one thing: protection against a hostile page opening a socket using
    credentials the browser attaches by itself. This socket has none. It
    authenticates with a JWT the client puts in its auth payload by hand, and
    a page on another origin can neither read that token nor cause it to be
    sent. The token is the boundary; the origin never was.

    Native clients also make the check incoherent in principle — they have no
    page, no origin, and no same-origin policy for one to mean anything
    against.
    """
    return "*"


def create_sio(settings: Settings) -> socketio.AsyncServer:
    sio = socketio.AsyncServer(
        async_mode="asgi",
        client_manager=socketio.AsyncRedisManager(settings.redis_url),
        cors_allowed_origins=realtime_allowed_origins(settings),
        logger=settings.debug,
        engineio_logger=False,
    )

    global _presence_redis
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    _presence_redis = redis

    async def session_user(sid: str) -> str:
        session = await sio.get_session(sid)
        user_id: str = session["user_id"]
        return user_id

    def ack_error(message: str, code: str = "error") -> dict[str, Any]:
        """Socket handlers answer with an ack rather than raising.

        A raised exception on a socket event vanishes into the server log and
        the client waits forever. An ack always comes back, so the composer
        can show the message as failed and offer a retry.
        """
        return {"ok": False, "code": code, "message": message}

    @sio.event
    async def connect(sid: str, environ: dict[str, Any], auth: dict[str, Any] | None) -> None:
        """Authenticate, then join every room this user belongs to.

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
        except TokTokError as exc:
            raise socketio.exceptions.ConnectionRefusedError(exc.message) from exc

        user_id = claims.subject
        await sio.save_session(sid, {"user_id": user_id})
        # Personal room: lets us push to a user across all their devices.
        await sio.enter_room(sid, user_room(user_id))

        async with session_scope() as db:
            conversation_ids = await ConversationService(db).conversation_ids_for(user_id)

        for conversation_id in conversation_ids:
            await sio.enter_room(sid, conversation_room(conversation_id))

        came_online = await presence.register(redis, user_id, sid)
        if came_online:
            await broadcast_presence(sio, user_id=user_id, status="online", rooms=conversation_ids)

        log.info("socket.connected", sid=sid, user_id=user_id, rooms=len(conversation_ids))

    @sio.event
    async def disconnect(sid: str) -> None:
        session = await sio.get_session(sid)
        user_id = session.get("user_id")
        if not user_id:  # pragma: no cover - connect refuses without one
            return

        went_offline = await presence.unregister(redis, user_id, sid)
        if went_offline:
            async with session_scope() as db:
                conversation_ids = await ConversationService(db).conversation_ids_for(user_id)
            await broadcast_presence(
                sio,
                user_id=user_id,
                status="offline",
                rooms=conversation_ids,
                last_seen_at=await presence.last_seen(redis, user_id),
            )

        log.info("socket.disconnected", sid=sid, user_id=user_id)

    @sio.on(ClientEvent.MESSAGE_SEND.value)
    async def on_message_send(sid: str, data: dict[str, Any]) -> dict[str, Any]:
        user_id = await session_user(sid)
        await presence.heartbeat(redis, user_id)

        conversation_id = data.get("conversation_id")
        message_id = data.get("id")
        if not conversation_id or (message_id and not is_valid_id(str(message_id))):
            return ack_error("That message was not valid.", "validation_error")

        try:
            attachments = [
                AttachmentRef.model_validate(ref) for ref in (data.get("attachments") or [])
            ]
            raw_voice = data.get("voice")
            voice = VoiceNoteInput.model_validate(raw_voice) if raw_voice else None
        except PydanticValidationError:
            return ack_error("That attachment was not valid.", "validation_error")

        try:
            async with session_scope() as db:
                media = MediaService(db, settings, get_storage_provider())
                message, created = await MessageService(db, media).send(
                    conversation_id=str(conversation_id),
                    sender_id=user_id,
                    message_id=str(message_id) if message_id else None,
                    body=data.get("body"),
                    message_type=str(data.get("type") or "text"),
                    reply_to_id=data.get("reply_to_id"),
                    attachments=attachments,
                    voice=voice,
                )
        except TokTokError as exc:
            return ack_error(exc.message, exc.code)

        if created:
            # skip_sid: the sender already rendered this optimistically, and
            # echoing it back would make it appear twice for a moment.
            await broadcast_message_new(sio, message, skip_sid=sid)
            # The other half of delivery, for members who are not connected,
            # plus the reading that follows. Queued, not awaited: the ack the
            # sender is waiting on must not hang on a push provider.
            #
            # This used to enqueue the push alone, so a message sent over the
            # socket was never read for commitments — the same class of
            # omission as the voice path, one job smaller.
            await after_message_sent(message.id)

        # "data" rather than "message": an ack also carries a human-readable
        # "message" when it fails, and one key cannot mean both a created
        # message and an error string.
        return {"ok": True, "data": message.model_dump(mode="json"), "created": created}

    @sio.on(ClientEvent.MESSAGE_READ.value)
    async def on_message_read(sid: str, data: dict[str, Any]) -> dict[str, Any]:
        user_id = await session_user(sid)
        await presence.heartbeat(redis, user_id)

        conversation_id = data.get("conversation_id")
        last_read_seq = data.get("last_read_seq")
        if not conversation_id or not isinstance(last_read_seq, int):
            return ack_error("That read receipt was not valid.", "validation_error")

        try:
            async with session_scope() as db:
                applied = await ConversationService(db).mark_read(
                    str(conversation_id), user_id, last_read_seq
                )
        except TokTokError as exc:
            return ack_error(exc.message, exc.code)

        await broadcast_receipt(
            sio,
            conversation_id=str(conversation_id),
            user_id=user_id,
            last_read_seq=applied,
            last_delivered_seq=applied,
        )
        return {"ok": True, "last_read_seq": applied}

    @sio.on(ClientEvent.TYPING_PING.value)
    async def on_typing_ping(sid: str, data: dict[str, Any]) -> dict[str, Any]:
        user_id = await session_user(sid)
        await presence.heartbeat(redis, user_id)

        conversation_id = data.get("conversation_id")
        if not conversation_id:
            return ack_error("That typing ping was not valid.", "validation_error")

        # Typing is ephemeral and low-stakes, but it still must not leak which
        # conversations exist: a non-member gets the same refusal as for a
        # conversation that was never created.
        try:
            async with session_scope() as db:
                await ConversationService(db).require_member(str(conversation_id), user_id)
        except TokTokError as exc:
            return ack_error(exc.message, exc.code)

        await broadcast_typing(
            sio,
            conversation_id=str(conversation_id),
            user_id=user_id,
            typing=bool(data.get("typing", True)),
            skip_sid=sid,
        )
        return {"ok": True}

    @sio.on(ClientEvent.CONVERSATION_JOIN.value)
    async def on_conversation_join(sid: str, data: dict[str, Any]) -> dict[str, Any]:
        """Join a room opened after this socket connected.

        Starting a new conversation mid-session would otherwise leave the
        creator outside its room until they reconnect.
        """
        user_id = await session_user(sid)
        conversation_id = data.get("conversation_id")
        if not conversation_id:
            return ack_error("No conversation given.", "validation_error")

        try:
            async with session_scope() as db:
                await ConversationService(db).require_member(str(conversation_id), user_id)
        except TokTokError as exc:
            return ack_error(exc.message, exc.code)

        await sio.enter_room(sid, conversation_room(str(conversation_id)))
        return {"ok": True}

    return sio

"""Emitting to rooms.

One place that knows how a domain object becomes a socket payload, so the
HTTP handlers and the socket handlers cannot drift into emitting slightly
different shapes for the same event.

Payloads are built through the Pydantic models in ``events.py`` rather than
hand-rolled dicts — those models are what the TypeScript clients are
generated from, so anything emitted here is guaranteed to match what the
clients expect to receive.
"""

from __future__ import annotations

import datetime as dt

import socketio

from toktok.modules.messages.schemas import MessageOut
from toktok.realtime.events import (
    ConversationCreatedPayload,
    MessageNewPayload,
    MessageUpdatedPayload,
    PresenceUpdatePayload,
    ReceiptUpdatePayload,
    ServerEvent,
    TypingPayload,
)

CONVERSATION_ROOM = "conversation:{}"
USER_ROOM = "user:{}"


def conversation_room(conversation_id: str) -> str:
    return CONVERSATION_ROOM.format(conversation_id)


def user_room(user_id: str) -> str:
    return USER_ROOM.format(user_id)


async def broadcast_message_new(
    sio: socketio.AsyncServer, message: MessageOut, *, skip_sid: str | None = None
) -> None:
    payload = MessageNewPayload(
        id=message.id,
        conversation_id=message.conversation_id,
        sender_id=message.sender_id,
        seq=message.seq,
        type=message.type,
        body=message.body,
        reply_to_id=message.reply_to_id,
        created_at=message.created_at,
        meta=message.meta,
        attachments=[a.model_dump(mode="json") for a in message.attachments],
        voice=message.voice.model_dump(mode="json") if message.voice else None,
    )
    await sio.emit(
        ServerEvent.MESSAGE_NEW.value,
        payload.model_dump(mode="json"),
        room=conversation_room(message.conversation_id),
        skip_sid=skip_sid,
    )


async def broadcast_message_updated(sio: socketio.AsyncServer, message: MessageOut) -> None:
    payload = MessageUpdatedPayload(
        id=message.id,
        conversation_id=message.conversation_id,
        seq=message.seq,
        body=message.body,
        edited_at=message.edited_at,
        deleted_at=message.deleted_at,
    )
    await sio.emit(
        ServerEvent.MESSAGE_UPDATED.value,
        payload.model_dump(mode="json"),
        room=conversation_room(message.conversation_id),
    )


async def broadcast_receipt(
    sio: socketio.AsyncServer,
    *,
    conversation_id: str,
    user_id: str,
    last_read_seq: int | None = None,
    last_delivered_seq: int | None = None,
) -> None:
    payload = ReceiptUpdatePayload(
        conversation_id=conversation_id,
        user_id=user_id,
        last_read_seq=last_read_seq,
        last_delivered_seq=last_delivered_seq,
    )
    await sio.emit(
        ServerEvent.RECEIPT_UPDATE.value,
        payload.model_dump(mode="json"),
        room=conversation_room(conversation_id),
    )


async def broadcast_typing(
    sio: socketio.AsyncServer,
    *,
    conversation_id: str,
    user_id: str,
    typing: bool,
    skip_sid: str | None = None,
) -> None:
    payload = TypingPayload(conversation_id=conversation_id, user_id=user_id)
    event = ServerEvent.TYPING_START if typing else ServerEvent.TYPING_STOP
    await sio.emit(
        event.value,
        payload.model_dump(mode="json"),
        room=conversation_room(conversation_id),
        # The person typing does not need to be told that they are typing.
        skip_sid=skip_sid,
    )


async def broadcast_conversation_created(
    sio: socketio.AsyncServer,
    *,
    conversation_id: str,
    created_by: str,
    member_ids: list[str],
) -> None:
    """Tell each member's devices to join the new room.

    Sent to the per-user room, which every socket joins on connect, so this
    reaches people who were already online when the conversation was created
    — and works across pods, because the Redis manager routes it.
    """
    payload = ConversationCreatedPayload(conversation_id=conversation_id, created_by=created_by)
    body = payload.model_dump(mode="json")
    for member_id in member_ids:
        await sio.emit(ServerEvent.CONVERSATION_CREATED.value, body, room=user_room(member_id))


async def broadcast_presence(
    sio: socketio.AsyncServer,
    *,
    user_id: str,
    status: str,
    rooms: list[str],
    last_seen_at: dt.datetime | None = None,
) -> None:
    """Announce presence into each conversation the user belongs to.

    Presence is only interesting to people who share a conversation with you,
    so it goes to those rooms rather than being broadcast to everyone.
    """
    payload = PresenceUpdatePayload(
        user_id=user_id,
        status=status,
        last_seen_at=last_seen_at,
    )
    body = payload.model_dump(mode="json")
    for conversation_id in rooms:
        await sio.emit(
            ServerEvent.PRESENCE_UPDATE.value,
            body,
            room=conversation_room(conversation_id),
        )

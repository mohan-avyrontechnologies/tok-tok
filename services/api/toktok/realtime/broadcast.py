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

from toktok.modules.location.schemas import ShareOut
from toktok.modules.messages.schemas import MessageOut
from toktok.realtime.events import (
    ConversationCreatedPayload,
    LocationEndedPayload,
    LocationUpdatedPayload,
    MessageNewPayload,
    MessageUpdatedPayload,
    ObligationChange,
    ObligationChangedPayload,
    ObligationDuePayload,
    PresenceUpdatePayload,
    ReceiptUpdatePayload,
    ReminderChange,
    ReminderChangedPayload,
    ReminderDuePayload,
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
        # Last thing set, deliberately: the point of the stamp is the moment
        # the payload leaves, not the moment it started being built.
        emitted_at=dt.datetime.now(dt.UTC),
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


async def broadcast_reminder_due(
    sio: socketio.AsyncServer,
    *,
    user_id: str,
    reminder_id: str,
    title: str,
    due_at: dt.datetime,
    due_label: str,
    recurring: bool,
) -> None:
    """Tell the owner's devices a reminder came due.

    Into the per-user room only. A reminder belongs to exactly one person and
    there is no room shape here that could reach anybody else — which is the
    property that matters, rather than a filter somewhere that has to be
    remembered.

    This is the in-app half of delivery. Push is the other half and goes out
    through the provider registry, so a device that is asleep still hears
    about it; neither path knows about the other.
    """
    payload = ReminderDuePayload(
        reminder_id=reminder_id,
        title=title,
        due_at=due_at,
        due_label=due_label,
        recurring=recurring,
    )
    await sio.emit(
        ServerEvent.REMINDER_DUE.value,
        payload.model_dump(mode="json"),
        room=user_room(user_id),
    )


async def broadcast_reminder_changed(
    sio: socketio.AsyncServer,
    *,
    user_id: str,
    reminder_id: str,
    change: ReminderChange,
) -> None:
    """A reminder moved; any list this user has open is stale.

    Sent for every mutation rather than only the interesting ones: a person
    with the web app and the phone open should not have to pull to refresh
    after acting on the other device.
    """
    payload = ReminderChangedPayload(
        reminder_id=reminder_id,
        change=change,
    )
    await sio.emit(
        ServerEvent.REMINDER_CHANGED.value,
        payload.model_dump(mode="json"),
        room=user_room(user_id),
    )


async def broadcast_obligation_due(
    sio: socketio.AsyncServer,
    *,
    user_id: str,
    obligation_id: str,
    kind: str,
    state: str,
    task: str,
    deadline_at: dt.datetime | None,
    deadline_label: str,
    role: str,
    reason: str,
    counterparty: str | None = None,
    line: str = "",
    language: str | None = None,
) -> None:
    """Tell one person their devices should surface this obligation now.

    `user_id` is whoever is being told, not the owner — those differ for an
    escalation, where the point is that the owner has stopped answering. The
    caller decides; this only addresses the room.

    Into the per-user room, like a reminder, and for the same structural
    reason: there is no room shape here that could reach a third party, which
    is better than a filter somewhere that has to be remembered. A group's
    obligations are still one person's to answer for.

    This is the in-app half. Push is the other and goes through the provider
    registry; neither knows about the other. Whether either runs at all is
    `obligations_notify`, which the caller checks — not this function, because
    a broadcast helper that silently declined to broadcast would be the
    hardest kind of thing to debug.
    """
    payload = ObligationDuePayload(
        obligation_id=obligation_id,
        kind=kind,
        state=state,
        task=task,
        deadline_at=deadline_at,
        deadline_label=deadline_label,
        role=role,
        reason=reason,
        counterparty=counterparty,
        line=line,
        language=language,
    )
    await sio.emit(
        ServerEvent.OBLIGATION_DUE.value,
        payload.model_dump(mode="json"),
        room=user_room(user_id),
    )


async def broadcast_obligation_changed(
    sio: socketio.AsyncServer,
    *,
    user_ids: list[str],
    obligation_id: str,
    change: ObligationChange,
    state: str,
) -> None:
    """An obligation moved; every list showing it is stale.

    Takes a list of people rather than one, which is the difference from the
    reminder version and the whole point of an obligation: the owner and
    whoever is waiting both have it on a screen, and a completion that
    refreshed only one of them would leave the other chasing something already
    done.

    Sent for every mutation rather than only the interesting ones, so somebody
    with the web app and the phone open never has to pull to refresh after
    acting on the other device.

    Not a notification. This is UI freshness and nothing buzzes because of it,
    which is why it is not behind `obligations_notify` — a person looking at a
    stale list is not being nagged.
    """
    payload = ObligationChangedPayload(
        obligation_id=obligation_id,
        change=change,
        state=state,
    )
    body = payload.model_dump(mode="json")
    # Deduplicated: a promise made unprompted has no assigner, and a row
    # somebody reassigned to themselves would otherwise be told twice.
    for user_id in dict.fromkeys(user_ids):
        await sio.emit(ServerEvent.OBLIGATION_CHANGED.value, body, room=user_room(user_id))


async def broadcast_location_updated(sio: socketio.AsyncServer, share: ShareOut) -> None:
    """A live share moved.

    Into the conversation's room, because a share is visible to exactly the
    people the conversation is — the message carries the permission and there
    is no second model for it.

    Silently does nothing for a share with no position yet, which is a share
    that was created in the same breath and whose first point is still being
    written. The next publish carries it.
    """
    if share.latest is None:
        return

    payload = LocationUpdatedPayload(
        share_id=share.id,
        message_id=share.message_id,
        conversation_id=share.conversation_id,
        latitude=share.latest.latitude,
        longitude=share.latest.longitude,
        accuracy_m=share.latest.accuracy_m,
        recorded_at=share.latest.recorded_at,
    )
    await sio.emit(
        ServerEvent.LOCATION_UPDATED.value,
        payload.model_dump(mode="json"),
        room=conversation_room(share.conversation_id),
    )


async def broadcast_location_ended(sio: socketio.AsyncServer, share: ShareOut) -> None:
    """A live share stopped, expired, or lost its permission.

    Sent rather than inferred, because a share that simply goes quiet is
    indistinguishable from one that broke — and the difference is the whole
    reason somebody is watching it.
    """
    if share.ended_at is None:
        return

    payload = LocationEndedPayload(
        share_id=share.id,
        message_id=share.message_id,
        conversation_id=share.conversation_id,
        reason=share.end_reason or "stopped",
        ended_at=share.ended_at,
    )
    await sio.emit(
        ServerEvent.LOCATION_ENDED.value,
        payload.model_dump(mode="json"),
        room=conversation_room(share.conversation_id),
    )

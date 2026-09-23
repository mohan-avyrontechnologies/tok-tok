"""Push, for the people a socket could not reach.

The socket is the first half of delivery and covers everyone with the app
open. This is the other half: the phone in a pocket, the app swiped away, the
laptop shut. Without it a message sent at eleven at night is read whenever the
recipient next happens to open Tok-Tok, which for a chat product is the same
as not having been sent.

Three rules decide who hears about a message, and each exists because
violating it produces a specific annoyance rather than a specific bug.

**Not the sender.** Obvious, and still worth a line: their own devices are in
the conversation's membership like everyone else's.

**Not someone who is connected.** Presence is the closest thing the server has
to "the app is in front of them", and someone with the app open already got
the socket event — the in-app banner is the right way to tell them, and a
system notification on top of it is noise. This is also what keeps push off
the device that is *sending*, on the other phone the same person has open.

**Not a muted conversation.** ``muted_until`` is a person saying, in advance,
that this conversation is not worth interrupting them for. Honouring it only
in the UI while still buzzing the phone would make the setting a lie.

Everything here is best-effort and swallows its own failures. A notification
that did not go out is worth a log line; it is not worth failing a job that
will be retried and send the notification twice.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.db.models import Conversation, ConversationMember, Device, Message, Profile
from toktok.db.session import session_scope
from toktok.logging import get_logger
from toktok.providers.registry import get_push_provider
from toktok.realtime import presence

log = get_logger(__name__)

# The Android channel the app creates for conversation notifications. It has
# to match `CHANNELS.message` in apps/mobile/lib/alarms.ts — a name the device
# does not know falls back to a silent default, which looks like push being
# broken rather than misaddressed.
MESSAGE_CHANNEL = "messages"

# What a message says when its content is not text. The body of a push
# notification appears on a lock screen, so this is also the privacy line:
# a voice note's transcript is not put on it.
_PLACEHOLDER_BY_TYPE = {
    "voice": "Sent a voice message",
    "image": "Sent a photo",
    "file": "Sent a file",
}

# Lock screens truncate, but the payload travels regardless and FCM caps the
# whole message at 4KB. Cutting here keeps a pasted wall of text from eating
# that budget — and from sitting in Google's logs in full.
MAX_BODY_CHARS = 180


async def push_message(ctx: dict[str, Any], message_id: str) -> dict[str, Any]:
    """Notify the members of a conversation who are not currently connected.

    Takes an id rather than the message itself. The row is already committed
    by the time this runs, and re-reading it means a message edited or deleted
    in the second between sending and notifying is not announced in its old
    form.
    """
    provider = get_push_provider()
    redis: Redis = ctx["redis"]

    async with session_scope() as db:
        message = await db.scalar(select(Message).where(Message.id == message_id))
        if message is None or message.deleted_at is not None:
            # Deleted between the send and this job. Nothing to announce.
            return {"skipped": "gone"}
        if message.type == "system":
            # "Uday joined the group" is bookkeeping. It belongs in the thread
            # and nowhere near a lock screen.
            return {"skipped": "system"}

        sender_name = await db.scalar(
            select(Profile.display_name).where(Profile.user_id == message.sender_id)
        )
        conversation = await db.scalar(
            select(Conversation).where(Conversation.id == message.conversation_id)
        )
        recipients = await _recipients(db, message)
        if not recipients:
            return {"skipped": "no recipients"}

        offline = [
            user_id
            for user_id, status in (await presence.snapshot(redis, recipients)).items()
            if status != "online"
        ]
        if not offline:
            # Everyone is connected; the socket already told them.
            return {"skipped": "all online", "recipients": len(recipients)}

        tokens = list(
            (await db.scalars(select(Device.push_token).where(Device.user_id.in_(offline)))).all()
        )

    if not tokens:
        return {"skipped": "no devices", "offline": len(offline)}

    title = _title(sender_name, conversation)
    result = await provider.send(
        tokens=tokens,
        title=title,
        body=_body(message),
        # Enough for a tap to open the thread instead of the chat list.
        data={
            "type": "message",
            "conversation_id": message.conversation_id,
            "message_id": message.id,
        },
        channel=MESSAGE_CHANNEL,
        # One line per conversation. Ten messages while the phone was face
        # down should be one entry that says the latest, not ten entries.
        tag=f"conversation:{message.conversation_id}",
    )

    await prune(result.invalid_tokens)
    log.info(
        "push.message",
        message_id=message_id,
        offline=len(offline),
        devices=len(tokens),
        delivered=len(result.delivered),
    )
    return {"delivered": len(result.delivered), "devices": len(tokens)}


async def _recipients(db: AsyncSession, message: Message) -> list[str]:
    """Everyone who should hear about this message.

    The membership minus the sender, minus anyone whose mute is still running.
    A mute that has expired is not a mute — ``muted_until`` is a moment, not a
    flag, so the comparison is against now rather than against NULL.
    """
    now = dt.datetime.now(dt.UTC)
    rows = await db.execute(
        select(ConversationMember.user_id, ConversationMember.muted_until).where(
            ConversationMember.conversation_id == message.conversation_id,
            ConversationMember.user_id != message.sender_id,
        )
    )
    return [
        user_id for user_id, muted_until in rows.all() if muted_until is None or muted_until <= now
    ]


def _title(sender_name: str | None, conversation: Conversation | None) -> str:
    """Who it is from, and where.

    A direct message is titled with the sender alone, because the sender *is*
    the conversation. A group needs both — "Uday" over a notification from a
    group of nine says nothing about which nine.
    """
    who = sender_name or "Someone"
    if conversation is not None and conversation.type != "direct" and conversation.title:
        return f"{who} · {conversation.title}"
    return who


def _body(message: Message) -> str:
    """One line describing the message, safe to show on a locked phone."""
    if message.type != "text":
        return _PLACEHOLDER_BY_TYPE.get(message.type, "Sent an attachment")
    text = (message.body or "").strip()
    if not text:
        return "Sent a message"
    if len(text) <= MAX_BODY_CHARS:
        return text
    return text[: MAX_BODY_CHARS - 1].rstrip() + "…"


async def prune(invalid_tokens: list[str]) -> None:
    """Forget tokens the provider called permanently dead.

    Shared with the reminder sweep rather than written twice: an uninstalled
    app will never accept another notification, and keeping its token means
    every future send pays for a call that cannot succeed.

    Deleted by token alone, with no user filter. The provider has just told us
    this token addresses nothing; whose row it is does not change that.
    """
    if not invalid_tokens:
        return

    async with session_scope() as db:
        await db.execute(delete(Device).where(Device.push_token.in_(invalid_tokens)))
    log.info("push.pruned_devices", count=len(invalid_tokens))

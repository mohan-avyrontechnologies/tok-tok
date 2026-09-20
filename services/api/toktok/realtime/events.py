"""The socket contract.

Event names and payload shapes are declared here once. ``scripts/generate-client``
exports these models as JSON Schema and generates TypeScript into
``packages/contracts``, so web and (later) React Native share exactly this
vocabulary. A renamed field breaks the client build rather than production.

Socket payloads never appear in the OpenAPI document, which is why they need
their own export path.
"""

from __future__ import annotations

import datetime as dt
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ServerEvent(StrEnum):
    """Events the server emits."""

    MESSAGE_NEW = "message:new"
    MESSAGE_UPDATED = "message:updated"
    RECEIPT_UPDATE = "receipt:update"
    TYPING_START = "typing:start"
    TYPING_STOP = "typing:stop"
    PRESENCE_UPDATE = "presence:update"
    VOICE_TRANSCRIBED = "voice:transcribed"
    ROUTING_SUGGESTION = "routing:suggestion"
    CONVERSATION_CREATED = "conversation:created"
    # A reminder came due. Sent to the owner's own room and nobody else's.
    REMINDER_DUE = "reminder:due"
    # A reminder was created, edited, snoozed, completed or cancelled —
    # possibly on another device. The list this user is looking at is stale.
    REMINDER_CHANGED = "reminder:changed"


class ClientEvent(StrEnum):
    """Events the server accepts."""

    MESSAGE_SEND = "message:send"
    MESSAGE_READ = "message:read"
    TYPING_PING = "typing:ping"
    CONVERSATION_JOIN = "conversation:join"


# ---------------------------------------------------------------------------
# Payloads
# ---------------------------------------------------------------------------
class SocketPayload(BaseModel):
    """Base for every socket payload.

    ``extra="forbid"`` is not just server-side strictness: it puts
    ``additionalProperties: false`` into the exported JSON Schema, which is
    what stops the generated TypeScript falling back to an index signature
    and silently accepting fields that do not exist.
    """

    model_config = ConfigDict(extra="forbid")


class MessageNewPayload(SocketPayload):
    id: str
    conversation_id: str
    sender_id: str | None
    seq: int
    type: Literal["text", "voice", "image", "file", "system"]
    body: str | None = None
    reply_to_id: str | None = None
    created_at: dt.datetime
    # Structured payload for system messages ("X added Y"), rendered into the
    # reader's language by the client.
    meta: dict[str, Any] = Field(default_factory=dict)
    # Files on the message, and voice metadata, so a picture or a voice note
    # renders on arrival without a follow-up fetch.
    attachments: list[dict[str, Any]] = Field(default_factory=list)
    voice: dict[str, Any] | None = None


class MessageUpdatedPayload(SocketPayload):
    id: str
    conversation_id: str
    seq: int
    body: str | None = None
    edited_at: dt.datetime | None = None
    deleted_at: dt.datetime | None = None


class ReceiptUpdatePayload(SocketPayload):
    conversation_id: str
    user_id: str
    # Receipts advance a watermark rather than naming each message, so a
    # client catching up after a week is one event, not a thousand.
    last_delivered_seq: int | None = None
    last_read_seq: int | None = None


class TypingPayload(SocketPayload):
    conversation_id: str
    user_id: str


class PresenceUpdatePayload(SocketPayload):
    user_id: str
    status: Literal["online", "away", "offline"]
    last_seen_at: dt.datetime | None = None


class VoiceTranscribedPayload(SocketPayload):
    message_id: str
    conversation_id: str
    transcript: str
    language: str
    confidence: float


class RoutingCandidate(SocketPayload):
    """One resolved recipient, with the evidence behind it.

    ``confidence`` below the auto-send threshold means the composer must ask
    rather than send. The per-signal breakdown is kept so a misroute can be
    explained after the fact instead of guessed at.
    """

    target_type: Literal["user", "group"]
    target_id: str
    display_name: str
    confidence: float = Field(ge=0.0, le=1.0)
    signals: dict[str, float] = Field(default_factory=dict)


class RoutingSuggestionPayload(SocketPayload):
    routing_id: str
    transcript: str
    language: str
    message_body: str
    candidates: list[RoutingCandidate]
    requires_confirmation: bool


class ConversationCreatedPayload(SocketPayload):
    """Someone opened a conversation that includes you.

    Sockets join their conversation rooms at connect time, so a conversation
    created afterwards has no room membership for anyone who was already
    online. This tells them to join, which is what makes "message someone for
    the first time" arrive live rather than on their next reload.
    """

    conversation_id: str
    created_by: str


class MessageSendPayload(SocketPayload):
    # Client-minted ULID: the same value on every retry, which is what makes
    # send idempotent when the socket drops mid-flight.
    id: str
    conversation_id: str
    type: Literal["text", "voice", "image", "file"] = "text"
    body: str | None = None
    reply_to_id: str | None = None
    attachment_ids: list[str] = Field(default_factory=list)


class MessageReadPayload(SocketPayload):
    conversation_id: str
    last_read_seq: int


class TypingPingPayload(SocketPayload):
    conversation_id: str


class ConversationJoinPayload(SocketPayload):
    conversation_id: str


class ReminderDuePayload(SocketPayload):
    """A reminder just came due.

    Carries enough to show a banner without a round trip — the title is the
    whole content of a reminder — and is emitted only into the owner's own
    room. English, like everything else about a reminder.
    """

    reminder_id: str
    title: str
    due_at: dt.datetime
    # "Today · 10:00 AM", rendered server-side so every client agrees.
    due_label: str
    # True when another firing is already scheduled, so the client can say
    # "next on Monday" rather than implying this was the last one.
    recurring: bool


class ReminderChangedPayload(SocketPayload):
    """A reminder moved, on this device or another one."""

    reminder_id: str
    change: Literal["created", "updated", "snoozed", "completed", "cancelled", "paused", "resumed"]


# Consumed by the client generator. Keep in sync with the event enums above.
SERVER_EVENT_PAYLOADS: dict[ServerEvent, type[BaseModel]] = {
    ServerEvent.MESSAGE_NEW: MessageNewPayload,
    ServerEvent.MESSAGE_UPDATED: MessageUpdatedPayload,
    ServerEvent.RECEIPT_UPDATE: ReceiptUpdatePayload,
    ServerEvent.TYPING_START: TypingPayload,
    ServerEvent.TYPING_STOP: TypingPayload,
    ServerEvent.PRESENCE_UPDATE: PresenceUpdatePayload,
    ServerEvent.VOICE_TRANSCRIBED: VoiceTranscribedPayload,
    ServerEvent.ROUTING_SUGGESTION: RoutingSuggestionPayload,
    ServerEvent.CONVERSATION_CREATED: ConversationCreatedPayload,
    ServerEvent.REMINDER_DUE: ReminderDuePayload,
    ServerEvent.REMINDER_CHANGED: ReminderChangedPayload,
}

CLIENT_EVENT_PAYLOADS: dict[ClientEvent, type[BaseModel]] = {
    ClientEvent.MESSAGE_SEND: MessageSendPayload,
    ClientEvent.MESSAGE_READ: MessageReadPayload,
    ClientEvent.TYPING_PING: TypingPingPayload,
    ClientEvent.CONVERSATION_JOIN: ConversationJoinPayload,
}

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

from toktok.modules.messages.schemas import AttachmentRef, VoiceNoteInput


class ServerEvent(StrEnum):
    """Events the server emits."""

    MESSAGE_NEW = "message:new"
    MESSAGE_UPDATED = "message:updated"
    MESSAGE_CLASSIFIED = "message:classified"
    MESSAGE_ANNOUNCED = "message:announced"
    MESSAGE_TRANSLATED = "message:translated"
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
    # An obligation needs this person's attention now: a nudge for an answer
    # they owe, a deadline coming up, one that has passed. Into the room of
    # whoever is being told — which is the owner for most events and the
    # assigner for an escalation.
    #
    # Deliberately separate from `reminder:due` rather than reusing it. An
    # obligation has a state, a counterparty and things you can do to it that
    # a reminder has none of, and a client that cannot tell them apart cannot
    # offer "mark it done" on one and "snooze" on the other.
    OBLIGATION_DUE = "obligation:due"
    # An obligation moved — somebody completed it, the sweep made it overdue,
    # it was reassigned. Any list showing it is stale.
    OBLIGATION_CHANGED = "obligation:changed"
    # A live location share moved. Into the conversation's room, because a
    # share is visible to exactly the people the conversation is — there is no
    # second permission model for it.
    #
    # Its own event rather than a `message:updated`: that one carries the
    # body and every client applies it, so sending a position through it
    # would blank the message on every open thread. The same mistake
    # `message:classified` exists to avoid.
    LOCATION_UPDATED = "location:updated"
    # A live share stopped, expired, or lost permission. Separate from the
    # update because the map has to stop expecting more — a share that simply
    # goes quiet is indistinguishable from one that broke.
    LOCATION_ENDED = "location:ended"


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
    # Stamped the instant before this goes onto the wire.
    #
    # Here to answer one question that was otherwise unanswerable from
    # either end: a message that arrives fifteen seconds late is late
    # somewhere, and "somewhere" is three places that look identical from
    # the outside — the server holding it between commit and emit, the wire
    # (Redis fan-out, then the transport), or the client not having a socket
    # at the moment it was sent and picking the message up on a later
    # refetch.
    #
    # `emitted_at - created_at` is two server clocks and is therefore exact.
    # `received_at - emitted_at` crosses to the phone's clock and carries
    # whatever skew that has, which is fine for the purpose: the skew is
    # constant across messages, so it sets a baseline and a fifteen-second
    # delay shows up as fifteen seconds above it.
    #
    # Optional because it is diagnostic. A client that has never heard of it
    # is unaffected, and an emitter that does not set it is not wrong.
    emitted_at: dt.datetime | None = None


class MessageUpdatedPayload(SocketPayload):
    id: str
    conversation_id: str
    seq: int
    body: str | None = None
    edited_at: dt.datetime | None = None
    deleted_at: dt.datetime | None = None


class MessageClassifiedPayload(SocketPayload):
    """The label, once the worker has decided on one.

    A event of its own rather than a `message:updated`, and the reason is
    narrow and important: `message:updated` carries the body, and every
    client applies it. A classification does not know the body — it is not
    an edit — so reusing that event would mean sending `body: null` and
    watching every open thread blank its own messages.

    Carries the minimum: which message, and what it is. Arrives a moment
    after the words do, because the model runs after delivery.
    """

    id: str
    conversation_id: str
    category: str


class MessageTranslatedPayload(SocketPayload):
    """The message rendered in one language, once the worker has made it.

    Its own event for the same reason `message:classified` is: `message:updated`
    carries the body and every client applies it, so announcing a translation
    through it would overwrite the original with a rendering — and the
    original is the record.

    Sent to the conversation rather than to one reader. Everybody in a group
    who chose this language wants the same text, and a client simply ignores
    a language that is not the one it is showing.

    Arrives a moment after the words do, which is the intended order. A
    message is readable the instant it lands and readable *in your language*
    a second later; the alternative is a thread that shows nothing until a
    model answers.
    """

    id: str
    conversation_id: str
    # Which language this rendering is in — not the reader's, not the source.
    # A client holding a different one drops it.
    language: str
    text: str


class MessageAnnouncedPayload(SocketPayload):
    """Said out loud to one person, in their own words.

    Sent to a user room rather than a conversation room, which is the point:
    the line has the recipient's name in it and is in their language, and in
    a group only the people a message was actually aimed at should hear
    anything. Broadcasting it would both say the wrong name and tell the
    whole room who was addressed.

    Only reaches somebody with the app open. The same decision for a phone
    that is not produces a push notification instead, carrying the same
    line — two transports for one announcement, because a tab can speak and
    a closed app cannot.
    """

    message_id: str
    conversation_id: str
    category: str
    # The finished sentence, built server-side so both transports say the
    # same thing.
    line: str
    # What to speak it in. The client has this on its own profile too, but
    # sending it keeps the announcement self-contained.
    language: str | None = None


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
    # Storage keys, matching `SendMessageRequest` over HTTP — the same two
    # fields, because it is the same act by a different transport.
    #
    # This said `attachment_ids: list[str]` until now, and `on_message_send`
    # has never read such a field: it reads `attachments` and validates each
    # entry as an `AttachmentRef`. So the published contract described a socket
    # that could not send a file, and the web had to cast its payload to
    # `never` to send one at all. Declared properly, both clients get the
    # checking this package exists to provide.
    attachments: list[AttachmentRef] = Field(default_factory=list)
    voice: VoiceNoteInput | None = None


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


#: What happened to a reminder.
#:
#: A named alias rather than an inline `Literal`, so that
#: `broadcast_reminder_changed` can take *this* type instead of `str` and a
#: value missing from the list becomes a type error at the call site rather
#: than a 500 at runtime. See `ObligationChange`.
ReminderChange = Literal[
    "created",
    "updated",
    "snoozed",
    "completed",
    "cancelled",
    "paused",
    "resumed",
    # Taken off the list for good, as opposed to `cancelled`, which stays
    # visible under Done.
    "deleted",
]


class ReminderChangedPayload(SocketPayload):
    """A reminder moved, on this device or another one."""

    reminder_id: str
    change: ReminderChange


class ObligationDuePayload(SocketPayload):
    """Something somebody owes needs attention now.

    Carries enough to draw the row without a round trip, because this arrives
    as a banner and a banner that has to fetch before it can say anything is a
    banner that appears blank first.

    `role` is the one field a reminder has no equivalent of, and the reason
    this is its own event: the same obligation reaches two people for opposite
    reasons. The owner is being asked to do something; the person waiting is
    being told it is late. One payload, read differently, beats two events
    that would drift apart.
    """

    obligation_id: str
    # 'assignment' | 'question' | 'promise' | 'information'
    kind: str
    # Where it has got to. The client decides which actions to offer from
    # this, so it travels with every notification rather than being looked up.
    state: str
    # In the words that were used. Not tidied — see the `task` column.
    task: str
    deadline_at: dt.datetime | None = None
    # "Today · 5:30 PM", or "no deadline". Rendered server-side so every
    # client agrees about what "today" means in this person's zone.
    deadline_label: str = ""
    # Who this is being said to, and therefore what it means.
    role: Literal["owner", "waiting"] = "owner"
    # Why they are hearing about it now. Not the state: a row can be `overdue`
    # for a week and only be nudged about three times.
    reason: Literal[
        "awaiting_response", "deadline_approaching", "deadline_passed", "escalation"
    ] = "awaiting_response"
    # The other party, by display name, when there is one. A nudge that cannot
    # say who is waiting is a nudge about nothing in particular.
    counterparty: str | None = None
    # The sentence to read out loud, for a device with the app open.
    #
    # Carried here rather than built on the device, for the same reason the
    # push carries it: the wording and the language are the server's, so a
    # phone and a tab cannot disagree about what a task is called — and the
    # device's only job is to say it. Empty when this one is not to be spoken,
    # which is the person's switch, an insistent task that arrives as an alarm
    # instead, or a task whose words are blank.
    line: str = ""
    language: str | None = None


#: What happened to an obligation.
#:
#: The machine's own vocabulary plus the two the engine reports for rows
#: appearing and being corrected.
#:
#: A named alias, and both `broadcast_obligation_changed` and the router's
#: `_changed` take it rather than `str`. That is the fix for the trap
#: described on the payload below: while those took `str`, a value missing
#: from this list was invisible to mypy and only failed when Pydantic
#: validated the payload — inside the broadcast, after the work had
#: committed. It is now a type error at the call site.
ObligationChange = Literal[
    "created",
    "updated",
    "accepted",
    "promised",
    "declined",
    "completed",
    "cancelled",
    "reassigned",
    "snoozed",
    # One occurrence of a repeat was ticked off and the thing is still live.
    # Distinct from `completed` on purpose: a client told "completed" moves
    # the row to Done, and this row did not go there.
    "occurrence_completed",
    # Held by the person, and started again. Obligations can be paused as of
    # item 7 stage 3; this list is what lets an endpoint say so.
    "paused",
    "resumed",
    # Chasing something that had been given up on. Reachable because the
    # reminder surface reports the two endings nobody chose as `pending`, so
    # a client can act on one — see `modules/reminders/as_obligations`.
    "revived",
    "due_soon",
    "overdue",
    "abandoned",
    "unacknowledged",
    # The confirmation gate and the nag loop.
    "confirmed",
    "dismissed",
    "triggered",
    # Off the list for good.
    "deleted",
]


class ObligationChangedPayload(SocketPayload):
    """An obligation moved, here or on another device or by the sweep.

    `change` is the state machine's own vocabulary rather than a second set of
    words — `core.obligations.Event` plus the two the engine reports for rows
    appearing and being corrected. A client that wants to know what happened
    reads the event; one that only wants to refetch ignores it.

    ## This list is load-bearing, and it has already bitten once

    A closed `Literal` means a value missing from it is a *validation error*,
    raised inside the broadcast that every mutating endpoint calls on its way
    out. So adding an event to the machine and forgetting this list does not
    produce a wrong label on a socket event — it produces a 500 from the
    endpoint that did the work, after the work has been committed.

    That is what happened to `confirmed`, `dismissed` and `triggered`: the
    database row moved correctly, the response never came back, and the phone
    showed nothing at all because the two call sites also ignored the error.

    So: a new `machine.Event` needs a line here. There is a test that fails
    if one is missing — and until item 7 it only spot-checked six of them,
    which is why `occurrence_completed` was added to the machine and not to
    this list. It now compares the whole set.
    """

    obligation_id: str
    change: ObligationChange
    # Where it ended up, so a client can move the row between the four views
    # without refetching all of them.
    state: str


# Consumed by the client generator. Keep in sync with the event enums above.
class LocationUpdatedPayload(SocketPayload):
    """A live share moved.

    Into the conversation's room, because a share is visible to exactly the
    people the conversation is — the message carries the permission and there
    is no second model for it.

    Carries the position and nothing else about the message. A client that
    does not have the thread open ignores it; one that does moves a marker.
    """

    share_id: str
    message_id: str
    conversation_id: str
    latitude: float
    longitude: float
    accuracy_m: float | None = None
    # When the fix was taken, not when it was sent. Out-of-order delivery is
    # normal for a phone coming out of a tunnel, and a map that trusts arrival
    # order draws the track going backwards.
    recorded_at: dt.datetime


class LocationEndedPayload(SocketPayload):
    """A live share stopped.

    Separate from the update, because the recipient's map has to stop
    expecting more. A share that simply goes quiet is indistinguishable from
    one that broke, and the difference is the whole reason somebody watches
    it.

    ``reason`` is carried because the four are not interchangeable on screen:
    "sharing ended" for a deliberate stop, an end time for an expiry, and
    something the *sender* needs telling about when permission was withdrawn.
    """

    share_id: str
    message_id: str
    conversation_id: str
    reason: str
    ended_at: dt.datetime


SERVER_EVENT_PAYLOADS: dict[ServerEvent, type[BaseModel]] = {
    ServerEvent.MESSAGE_NEW: MessageNewPayload,
    ServerEvent.LOCATION_UPDATED: LocationUpdatedPayload,
    ServerEvent.LOCATION_ENDED: LocationEndedPayload,
    ServerEvent.MESSAGE_UPDATED: MessageUpdatedPayload,
    ServerEvent.MESSAGE_CLASSIFIED: MessageClassifiedPayload,
    ServerEvent.MESSAGE_ANNOUNCED: MessageAnnouncedPayload,
    ServerEvent.MESSAGE_TRANSLATED: MessageTranslatedPayload,
    ServerEvent.RECEIPT_UPDATE: ReceiptUpdatePayload,
    ServerEvent.TYPING_START: TypingPayload,
    ServerEvent.TYPING_STOP: TypingPayload,
    ServerEvent.PRESENCE_UPDATE: PresenceUpdatePayload,
    ServerEvent.VOICE_TRANSCRIBED: VoiceTranscribedPayload,
    ServerEvent.ROUTING_SUGGESTION: RoutingSuggestionPayload,
    ServerEvent.CONVERSATION_CREATED: ConversationCreatedPayload,
    ServerEvent.REMINDER_DUE: ReminderDuePayload,
    ServerEvent.REMINDER_CHANGED: ReminderChangedPayload,
    ServerEvent.OBLIGATION_DUE: ObligationDuePayload,
    ServerEvent.OBLIGATION_CHANGED: ObligationChangedPayload,
}

CLIENT_EVENT_PAYLOADS: dict[ClientEvent, type[BaseModel]] = {
    ClientEvent.MESSAGE_SEND: MessageSendPayload,
    ClientEvent.MESSAGE_READ: MessageReadPayload,
    ClientEvent.TYPING_PING: TypingPingPayload,
    ClientEvent.CONVERSATION_JOIN: ConversationJoinPayload,
}

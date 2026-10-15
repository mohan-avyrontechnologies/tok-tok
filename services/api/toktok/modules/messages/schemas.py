"""Message shapes."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from toktok.modules.media.rules import MAX_VOICE_DURATION_MS, MAX_WAVEFORM_PEAKS
from toktok.modules.media.schemas import AttachmentOut

# "location" is sendable but not through `POST /messages`: a share has to
# create its row and its first point in the same transaction as the message,
# so `modules/location` owns that path. It appears here because every client
# has to be able to *read* one.
MessageType = Literal["text", "voice", "image", "file", "system", "location"]


class VoiceNoteOut(BaseModel):
    duration_ms: int
    # Downsampled amplitude peaks, so the client draws the waveform without
    # decoding the audio first.
    waveform_peaks: list[float]
    # Filled in by P5's transcription pipeline; null until then.
    transcript: str | None = None
    language: str | None = None


class AssistMark(BaseModel):
    """What Tok-Tok noticed in a message, shown under it.

    Present only when something was actually found. A message read and
    found to contain nothing carries no mark, because a badge saying "no
    commitment here" on every line would be worse than no feature at all.
    """

    # 'reply_required' or 'promise'. Never 'none' — that carries no mark.
    kind: Literal["reply_required", "promise"]
    # The same short phrase the reminder will use, so the marker and the
    # reminder somebody gets hours later plainly describe one thing.
    summary: str


class MessageOut(BaseModel):
    id: str
    conversation_id: str
    sender_id: str | None
    seq: int
    type: MessageType
    body: str | None
    reply_to_id: str | None
    created_at: dt.datetime
    edited_at: dt.datetime | None
    deleted_at: dt.datetime | None
    # Populated for type='system': the structured event, so the client can
    # render it in the reader's own language rather than showing a sentence
    # the server baked in English.
    meta: dict[str, Any] = Field(default_factory=dict)
    # What the message is about, from `core.announcements.CATEGORIES`, shown
    # as a small label in the thread. Null for three different reasons that
    # all mean the same thing on screen: not classified yet, nothing to
    # classify, or the classifier could not be reached.
    category: str | None = None
    # The language `body` is written in. Null on every message written before
    # the column existed, which means "nobody declared one" rather than
    # English — the client must not label it.
    language: str | None = None
    # `body` rendered in the language *this reader* chose, when that differs
    # from `language` and a translation has been made.
    #
    # Null in three situations the client treats identically by showing
    # `body`: the message is already in the reader's language, nobody declared
    # a language so there is nothing to translate from, or the translation has
    # not landed yet. The last one is the common case for a second or two
    # after a message arrives, and `message:translated` fills it in — which is
    # why this is allowed to be null rather than making anybody wait for it.
    #
    # `body` is always the original. This is the rendering, and the client
    # shows it with the original one tap away.
    translated_body: str | None = None
    # What the speaker actually said, when `body` is a rendering of it.
    #
    # Only voice messages have this. A spoken message is stored canonically
    # in English so that every language is produced from one agreed text, and
    # this is the sentence that was really spoken — what "Show original"
    # reveals.
    #
    # Null for everything typed, where `body` already is the original.
    original_body: str | None = None
    original_language: str | None = None
    attachments: list[AttachmentOut] = Field(default_factory=list)
    voice: VoiceNoteOut | None = None
    # Set when reading this message found a commitment in it. Null
    # for the overwhelming majority of messages.
    assist: AssistMark | None = None


class AttachmentRef(BaseModel):
    """What the client names after uploading.

    Only the key and the original filename: everything else about the object
    is read back from storage, because the client's claims are not evidence.
    """

    model_config = ConfigDict(extra="forbid")

    storage_key: str
    original_filename: str | None = None


class VoiceNoteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    duration_ms: Annotated[int, Field(gt=0, le=MAX_VOICE_DURATION_MS)]
    waveform_peaks: Annotated[list[float], Field(max_length=MAX_WAVEFORM_PEAKS)] = Field(
        default_factory=list
    )


class SendMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The client mints this before sending and reuses it on retry, which is
    # what makes send idempotent over a flaky connection. Omit it and the
    # server assigns one, but then a retry creates a duplicate.
    id: str | None = None
    body: Annotated[str, Field(max_length=8000)] | None = None
    type: Literal["text", "image", "file", "voice"] = "text"
    reply_to_id: str | None = None
    # Keys from upload tickets. At most a handful: a message is not an album.
    attachments: Annotated[list[AttachmentRef], Field(max_length=10)] = Field(default_factory=list)
    voice: VoiceNoteInput | None = None


class EditMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: Annotated[str, Field(min_length=1, max_length=8000)]


class MessagePage(BaseModel):
    messages: list[MessageOut]
    has_more: bool
    # Lets a client tell at a glance whether it is caught up, without
    # comparing against its own last-seen value from another response.
    conversation_last_seq: int

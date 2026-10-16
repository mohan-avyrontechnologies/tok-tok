"""What a recording looks like on the wire."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

RecordingKind = Literal["meeting", "call"]
RecordingStatus = Literal["pending", "transcribing", "ready", "failed"]


class Segment(BaseModel):
    """One speaker's turn. Empty fields where the shape was not recognised."""

    start: str
    speaker: str
    text: str


class ActionItem(BaseModel):
    what: str
    # Null when the transcript never made it clear, which is common and is
    # better said than guessed.
    who: str | None = None
    due: str | None = None
    # The same moment as an instant, when the transcript said one. Beside the
    # words rather than instead of them: "by Friday" is what somebody
    # recognises, and the instant is what a reminder can actually be set from.
    due_at: str | None = None
    # Where it applies, in the words that were used. Kept even when no saved
    # place matches it: it is what makes the suggestion recognisable, and it
    # is the text somebody would use to pick the place themselves.
    where: str | None = None
    # 'normal' | 'important' | 'medical'. Defaulted rather than required, so a
    # model that omits it produces a quiet task rather than no task.
    importance: str = "normal"
    # Whether the transcript asked *this* person to do it, including by name.
    #
    # Here as well as in the extraction schema because the recording screen
    # lists every action item from the meeting, and which ones are yours is
    # the first thing somebody wants to know when three people took something
    # on. Defaulted false: an item nobody attributed is not the reader's.
    for_me: bool = False


class RecordingOut(BaseModel):
    id: str
    kind: RecordingKind
    title: str
    status: RecordingStatus
    error: str | None
    language: str
    #: What was actually spoken, when it is known.
    #:
    #: Null for anything read before the question was asked, and null means
    #: unknown rather than "the same as `language`" — the clients must not
    #: assume the two agree, because the bug this field exists for was
    #: exactly that assumption. See the column.
    spoken_language: str | None = None
    duration_ms: int | None
    size_bytes: int | None
    created_at: dt.datetime

    # Absent until the worker has been. A list does not need them, so the
    # listing endpoint leaves them empty rather than sending every
    # transcript in the account down the wire.
    transcript: str | None = None
    summary: str | None = None
    segments: list[Segment] = []
    key_points: list[str] = []
    # The same reading in other languages, keyed by BCP-47 tag. Absent
    # languages simply have not been asked for yet.
    translations: dict[str, Any] = {}
    action_items: list[ActionItem] = []


class RecordingListResponse(BaseModel):
    recordings: list[RecordingOut]


class StartRecordingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: RecordingKind = "meeting"
    # Nobody names a meeting before it happens; the server picks a date if
    # this is absent and the person renames it after.
    title: Annotated[str, Field(max_length=200)] | None = None
    # What the summary comes back in, which need not be what was spoken.
    language: Annotated[str, Field(max_length=16)] = "en-IN"
    mime_type: Annotated[str, Field(max_length=128)]
    size_bytes: int


class StartRecordingResponse(BaseModel):
    recording: RecordingOut
    upload_url: str
    fields: dict[str, str]
    storage_key: str
    expires_in: int


class AttachRecordingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # What the recorder measured. Storage knows the byte count but not how
    # long anybody spoke for.
    duration_ms: int | None = None


class TranslateRecordingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # A BCP-47 tag the app offers. Validated against the supported set by the
    # service rather than by a Literal here, so adding a language is one list.
    language: Annotated[str, Field(min_length=2, max_length=16)]


class RenameRecordingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, Field(min_length=1, max_length=200)]


class PlaybackResponse(BaseModel):
    url: str

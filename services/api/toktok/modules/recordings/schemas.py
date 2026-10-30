"""What a recording looks like on the wire."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from toktok.core.ids import ID_LENGTH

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
    #: How plainly the recording states this, 0 to 1.
    #:
    #: On the wire because it is why one item became a task and the one
    #: underneath it became a suggestion, and a person asking "why is this on
    #: my list" is asking about this number. Zero when the model did not say,
    #: which is also every recording read before the field existed.
    confidence: float = 0.0


class SpeakerOut(BaseModel):
    """Who one of the transcript's voices belongs to.

    Both halves travel. `user_id` is what attribution runs on and `name` is
    what the transcript prints, and they are kept separately because a voice
    can have one without the other: somebody who is not in the app has only a
    name, and a person picked from the owner's contacts may have a name the
    owner has since changed.
    """

    user_id: str | None = None
    name: str | None = None
    #: Whether this is the person reading the screen. Sent rather than left
    #: to the client to work out by comparing ids, because "which one is me"
    #: is the question the whole feature is named after and it should not be
    #: answered differently on two platforms.
    is_me: bool = False


class RecordingOut(BaseModel):
    id: str
    kind: RecordingKind
    title: str
    # Who a call was with. Both null for meetings; for calls they degrade
    # separately — see the model. The client renders whichever exists.
    contact_user_id: str | None = None
    counterparty_text: str | None = None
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
    # Who each voice belongs to, keyed by the label the transcript used:
    # {"Speaker 1": {"user_id": ..., "name": "Dinesh", "is_me": true}}.
    #
    # Empty until somebody says, which is the truthful state — not a claim
    # that the labels are right.
    speakers: dict[str, SpeakerOut] = {}


class RecordingListResponse(BaseModel):
    recordings: list[RecordingOut]


class StartRecordingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: RecordingKind = "meeting"
    # Nobody names a meeting before it happens; the server picks a date if
    # this is absent and the person renames it after.
    title: Annotated[str, Field(max_length=200)] | None = None
    # For calls: who it was with, as far as the phone could tell. The name or
    # number the client resolved, and the Tok-Tok account if the client
    # matched one. Accepted on create rather than patched on later, so a call
    # recording is never visible in a list without its counterparty.
    counterparty_text: Annotated[str, Field(max_length=120)] | None = None
    contact_user_id: Annotated[str, Field(max_length=26)] | None = None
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


class MovedTask(BaseModel):
    """A task that now belongs to somebody else."""

    obligation_id: str
    task: str
    owner_id: str
    previous_owner_id: str


class SpeakerIn(BaseModel):
    """One voice, as the app says it."""

    model_config = ConfigDict(extra="forbid")

    #: Somebody in the app: the reader themselves, or one of the people they
    #: share a conversation with. Anybody else is refused — a voice mapped to
    #: a stranger would let a transcript assign work outside the account.
    user_id: Annotated[str, Field(max_length=ID_LENGTH)] | None = None
    #: What to call them above their words. Required when there is no
    #: `user_id`, since a voice with neither says nothing at all; filled from
    #: the person's profile when it is omitted alongside one.
    name: Annotated[str, Field(max_length=120)] | None = None


class SetSpeakersRequest(BaseModel):
    """The whole map, not a patch of it.

    Sent complete because that is how the screen holds it — a sheet with
    every voice in the recording listed — and because a partial update has no
    way to express "I was wrong about Speaker 2, clear it" that is not a
    second convention. An absent label is a cleared one.
    """

    model_config = ConfigDict(extra="forbid")

    speakers: dict[str, SpeakerIn]


class SetSpeakersResponse(BaseModel):
    recording: RecordingOut
    #: The tasks that changed hands as a result, so the screen can say so
    #: rather than silently rewriting what somebody is looking at.
    moved: list[MovedTask] = []
    #: How many *would* have moved and did not, because somebody had already
    #: accepted or finished them. Reported rather than hidden: a screen that
    #: quietly does three of five things is how this feature would lose the
    #: only thing it has, which is being believed.
    left_alone: int = 0


class RenameRecordingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, Field(min_length=1, max_length=200)]


class PlaybackResponse(BaseModel):
    url: str

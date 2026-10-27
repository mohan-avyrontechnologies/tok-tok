"""Voice routing shapes."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class RoutingCandidateOut(BaseModel):
    """One possible recipient, with the evidence behind it.

    The per-signal breakdown is sent to the client so the interface can say
    *why* it thinks this, and so a disputed delivery can be explained rather
    than argued about.
    """

    target_id: str
    target_type: Literal["user", "group"]
    display_name: str
    #: Both halves, which is what a picker has to show.
    #:
    #: `display_name` is the first name, so two namesakes arrive here looking
    #: identical — and this list exists precisely because they could not be
    #: told apart. Falls back to the display name for a group, and for
    #: anybody whose last name is not known.
    full_name: str
    confidence: float
    # Always emitted, so it is required rather than defaulted: a field with
    # a default is optional in the generated client, which would make every
    # call site defend against a shape the server never sends.
    signals: dict[str, float]


class RoutingTargetOut(BaseModel):
    """One name the speaker said, and who it might be."""

    spoken: str
    decision: Literal["confident", "ambiguous", "unresolved"]
    reason: str
    candidates: list[RoutingCandidateOut]


class RoutingOut(BaseModel):
    id: str
    transcript: str
    language: str
    intent: str
    message_body: str
    status: str
    targets: list[RoutingTargetOut]
    # False only when every name resolved confidently. The composer shows
    # chips either way; this decides whether it waits for a tap.
    requires_confirmation: bool
    # Non-zero only on an auto-send: how long the sender has to take it back.
    undo_seconds: int


class RouteTranscriptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transcript: Annotated[str, Field(min_length=1, max_length=8000)]
    language: str | None = None
    # The voice note this came from, so the audio travels with the message.
    source_attachment_id: str | None = None


class ConfirmRoutingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Who to actually send to. Re-checked against the speaker's own contacts
    # and groups rather than trusted.
    target_ids: Annotated[list[str], Field(min_length=1, max_length=8)]
    # The user may correct the words before sending.
    message_body: Annotated[str, Field(max_length=8000)] | None = None


class RoutingDelivery(BaseModel):
    routing_id: str
    message_ids: list[str]
    conversation_ids: list[str]
    auto_sent: bool
    undo_seconds: int


class TranscriptOut(BaseModel):
    """What was said, in English.

    This response is English-only by construction. ``text`` is the English
    meaning of the utterance whatever language it was spoken in, and the
    regional-language words are not a field here — not hidden, not optional,
    simply absent. A client cannot display what it was never sent.

    ``stub`` is part of the contract rather than an implementation detail:
    with no engine configured the pipeline still runs end to end, and the
    interface has to be able to say "type what you said" instead of showing
    placeholder text as though it were heard speech.
    """

    # English, always.
    text: str
    # The language that was *spoken*, as a tag. Useful to a client that wants
    # to say "heard Telugu"; it is a label, never a sample of the speech.
    language: str
    # The same language named in English ("Telugu"), so an interface can show
    # it without carrying its own tag-to-name table.
    language_name: str
    # Sarvam reports how sure it is about *which language* was spoken, not how
    # sure it is about the words. Kept for the audit trail and deliberately
    # not presented as transcription accuracy, which it is not.
    confidence: float
    duration_ms: int
    provider: str
    stub: bool

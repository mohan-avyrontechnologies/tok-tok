"""Language, translation and read-back shapes."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class LanguageOut(BaseModel):
    """One language the interface can offer.

    The web app renders its picker from this rather than holding its own copy,
    so enabling a language is a server-side change and the two cannot drift.
    """

    tag: str
    name: str
    # In its own script. A list of language names in English is no use to
    # someone looking for the one they actually read in.
    native_name: str
    script: str
    rtl: bool


class LanguageListResponse(BaseModel):
    languages: list[LanguageOut]
    default: str


class TranslateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Defaults to the reader's own preferred language.
    target_language: str | None = None


class TranslatedMessage(BaseModel):
    message_id: str
    language: str
    source_language: str | None
    text: str
    provider: str
    cached: bool
    # False when the message was already in the reader's language, so the
    # interface can say "already in Telugu" instead of showing an identical
    # copy underneath the original.
    translated: bool


class SpeakRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_language: str | None = None
    # Reading Telugu text with an English voice produces something nobody can
    # follow, so translation comes first unless explicitly refused.
    translate_first: bool = True


class SpokenMessage(BaseModel):
    message_id: str
    language: str
    # Null when synthesis is unavailable — better than a link to an empty file
    # that fails silently in the player.
    url: str | None
    duration_ms: int
    provider: str
    available: bool
    cached: bool

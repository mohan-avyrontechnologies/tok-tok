"""User and profile shapes."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

DisplayName = Annotated[str, Field(min_length=1, max_length=120)]

# Images only, and only formats every browser and both mobile platforms can
# decode. The allowlist is deliberately short — anything not on it is a
# rejection, never a best-effort attempt.
AVATAR_MIME_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})
AVATAR_MAX_BYTES = 5 * 1024 * 1024


class PublicProfile(BaseModel):
    """What any signed-in user may see about another.

    Email is absent on purpose: it is an identifier for signing in, not a
    thing other members of a group get to read.
    """

    id: str
    display_name: str
    avatar_url: str | None
    status_text: str | None
    preferred_language: str


class OwnProfile(PublicProfile):
    email: str | None
    phone: str | None
    name_variants: list[str]
    platform_role: str
    # IANA zone. Reminders are the feature that needs it — "tomorrow at
    # 10 AM" has no meaning without one — and it is on the private profile
    # rather than the public one because where somebody is is their business.
    timezone: str


class UpdateProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Every field optional: a PATCH that sets only the language must not
    # blank out the status text.
    display_name: DisplayName | None = None
    status_text: Annotated[str, Field(max_length=255)] | None = None
    preferred_language: Annotated[str, Field(min_length=2, max_length=16)] | None = None
    # Alternate spellings the voice resolver should also accept for this
    # person. Users can add the way their name is actually said.
    name_variants: Annotated[list[str], Field(max_length=10)] | None = None
    # An IANA zone name. Clients normally send this on their own from
    # Intl.DateTimeFormat().resolvedOptions().timeZone rather than making the
    # user pick from a list of four hundred entries.
    timezone: Annotated[str, Field(min_length=1, max_length=64)] | None = None

    @field_validator("display_name")
    @classmethod
    def strip_display_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Display name cannot be blank.")
        return cleaned

    @field_validator("name_variants")
    @classmethod
    def clean_variants(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        seen: list[str] = []
        for variant in value:
            cleaned = variant.strip()[:120]
            if cleaned and cleaned not in seen:
                seen.append(cleaned)
        return seen


class AvatarUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mime_type: str
    size_bytes: Annotated[int, Field(gt=0, le=AVATAR_MAX_BYTES)]

    @field_validator("mime_type")
    @classmethod
    def check_mime(cls, value: str) -> str:
        normalised = value.strip().lower()
        if normalised not in AVATAR_MIME_TYPES:
            allowed = ", ".join(sorted(AVATAR_MIME_TYPES))
            raise ValueError(f"Avatars must be one of: {allowed}.")
        return normalised


class AvatarUploadTicket(BaseModel):
    """Everything the client needs to POST the file straight to storage.

    The bytes never pass through the API — which matters more on a phone
    network than on a desk.
    """

    upload_url: str
    fields: dict[str, str]
    storage_key: str
    expires_in: int


class ConfirmAvatarRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    storage_key: str

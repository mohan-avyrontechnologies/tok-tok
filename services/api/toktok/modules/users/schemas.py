"""User and profile shapes."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from toktok.core.announcements import CATEGORIES
from toktok.core.person_names import MAX_HALF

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
    #: The name in the two halves it is stored in, and whether anybody has
    #: checked them.
    #:
    #: `names_confirmed_at` is null for every account whose name was split
    #: out of a single `display_name` by cutting it at the first space. The
    #: client asks once while it is null, because that split is a guess and
    #: the full name is what two people now get told apart by — see
    #: `core/person_names.py`.
    first_name: str = ""
    last_name: str | None = None
    names_confirmed_at: dt.datetime | None = None
    name_variants: list[str]
    platform_role: str
    # IANA zone. Reminders are the feature that needs it — "tomorrow at
    # 10 AM" has no meaning without one — and it is on the private profile
    # rather than the public one because where somebody is is their business.
    timezone: str
    # Whether this account sees the four obligation views instead of the seven
    # reminder categories. On the profile rather than its own endpoint, so
    # there is one place a client asks "what am I allowed to see" rather than
    # one per flag — and on the *private* profile because it is a fact about
    # this account's rollout and nobody else's business.
    #
    # Not on the session payload, which would avoid a request: `to_summary`
    # has no settings to read and threading them through every caller costs
    # more than the request saves on a screen that already makes one.
    obligations_ui: bool = False

    # --- what this person wants to be told, and when ---
    # Returned on the private profile because they are decisions about this
    # account. A settings screen reads them here rather than from an endpoint
    # of its own, so there is one request behind "show me my preferences".
    quiet_hours_enabled: bool = True
    quiet_start_hour: int = 21
    quiet_end_hour: int = 8
    notify_push: bool = True
    notify_obligations: bool = True
    #: When a task with no time and no place starts reminding you. Defaulted
    #: to the server's default so a client one version behind renders
    #: something true rather than an empty control.
    open_task_reminders: str = "after_1h"
    #: How long you wait for a reply before the asking starts. Defaulted to
    #: the server's default so a client one version behind renders something
    #: true rather than an empty control.
    reply_wait: str = "after_4h"
    # Null means "use preferred_language", which the client should render as
    # the language name rather than as an empty field.
    default_recording_language: str | None = None
    # Spoken announcements of work messages.
    announce_enabled: bool = True
    # Null means "has not chosen", which the server reads as all of the
    # announcing categories. An empty list is somebody who turned every one
    # of them off, and the two must not be collapsed — a settings screen
    # should render null as "all" rather than as nothing ticked.
    announce_categories: list[str] | None = None


#: Half a name, bounded the same way registration bounds it.
NameHalf = Annotated[str, Field(min_length=1, max_length=MAX_HALF)]


class UpdateProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Every field optional: a PATCH that sets only the language must not
    # blank out the status text.
    #: Not settable directly any more — derived from `first_name`.
    #:
    #: Kept on the request so a client one version behind can still rename
    #: somebody: it is split and applied as the two halves. Sending it
    #: alongside `first_name` is a contradiction, and `first_name` wins.
    display_name: DisplayName | None = None
    #: The two halves. Send both to answer the one-time "is this right?"
    #: prompt — doing so is what stamps `names_confirmed_at` and stops the
    #: asking.
    #:
    #: `last_name` is nullable *and* clearable: somebody with one name needs
    #: a way to say so, and the prompt exists precisely because the migration
    #: may have invented a surname out of the second half of a nickname.
    first_name: NameHalf | None = None
    last_name: NameHalf | None = None
    status_text: Annotated[str, Field(max_length=255)] | None = None
    preferred_language: Annotated[str, Field(min_length=2, max_length=16)] | None = None
    # Alternate spellings the voice resolver should also accept for this
    # person. Users can add the way their name is actually said.
    name_variants: Annotated[list[str], Field(max_length=10)] | None = None
    # An IANA zone name. Clients normally send this on their own from
    # Intl.DateTimeFormat().resolvedOptions().timeZone rather than making the
    # user pick from a list of four hundred entries.
    timezone: Annotated[str, Field(min_length=1, max_length=64)] | None = None

    # --- preferences ---
    # Hours are 0 to 23 local, in this account's own `timezone`. Bounded here as
    # well as in the database: a 25 reaching the sweep would make one person's
    # quiet window wrong in a way nothing reports, and the request is the only
    # place somebody is still around to be told.
    quiet_hours_enabled: bool | None = None
    quiet_start_hour: Annotated[int, Field(ge=0, le=23)] | None = None
    quiet_end_hour: Annotated[int, Field(ge=0, le=23)] | None = None
    notify_push: bool | None = None
    notify_obligations: bool | None = None
    #: When a task with no time and no place starts reminding you.
    #:
    #: One of "immediately", "after_1h", "after_4h", "when_i_ask". Refused
    #: rather than coerced, unlike the read path: a client sending a word
    #: this server has not heard of has a bug, and answering "saved" to a
    #: setting that was not saved is how somebody comes to believe they chose
    #: silence and then gets reminded anyway — or the reverse, which is worse.
    open_task_reminders: Literal["immediately", "after_1h", "after_4h", "when_i_ask"] | None = None
    #: How long somebody gets to answer your question before both of you
    #: hear about it. Same four values, and yours rather than theirs — see
    #: `User.reply_wait`.
    reply_wait: Literal["immediately", "after_1h", "after_4h", "when_i_ask"] | None = None
    # An empty string clears it back to "use my interface language". Null
    # means "leave it alone", which is what every other field here means, so
    # there has to be a way to say the other thing.
    default_recording_language: Annotated[str, Field(max_length=16)] | None = None
    announce_enabled: bool | None = None
    # Bounded by the known set rather than taken as given: an unknown
    # category stored here would be a setting that silently matches nothing,
    # and the request is the only place anybody is still around to be told.
    announce_categories: Annotated[list[str], Field(max_length=len(CATEGORIES))] | None = None

    @field_validator("announce_categories")
    @classmethod
    def known_categories(cls, value: list[str] | None) -> list[str] | None:
        """Refuse a category the classifier will never produce.

        Checked against `core.announcements.CATEGORIES` rather than
        restated as a `Literal`, so there is one list and it lives with the
        classifier. An unknown value stored here would be a setting that
        silently matches nothing — the screen would show it ticked and the
        phone would stay quiet, with nothing anywhere saying why.

        Deduplicated and ordered, so the stored value is comparable.
        """
        if value is None:
            return None
        unknown = sorted({item for item in value if item not in CATEGORIES})
        if unknown:
            raise ValueError(f"Not categories Tok-Tok uses: {', '.join(unknown)}.")
        return [category for category in CATEGORIES if category in set(value)]

    @model_validator(mode="after")
    def check_quiet_window(self) -> UpdateProfileRequest:
        """A window of zero length is not how quiet hours are switched off.

        `start == end` is what `core.obligations.policy_for` uses internally to
        mean "never quiet", so accepting it here would give a person a setting
        whose displayed hours say one thing and whose behaviour says another.
        Turning the feature off has its own field, and the error says so.

        Only checked when both arrive together: a PATCH that moves one hour is
        validated against the stored other one by the service, which is the
        only place that knows it.
        """
        if (
            self.quiet_start_hour is not None
            and self.quiet_end_hour is not None
            and self.quiet_start_hour == self.quiet_end_hour
        ):
            raise ValueError(
                "Quiet hours cannot start and end at the same hour. "
                "Set quiet_hours_enabled to false to turn them off."
            )
        return self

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

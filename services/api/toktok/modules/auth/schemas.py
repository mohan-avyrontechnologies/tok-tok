"""Auth request and response shapes.

These become the TypeScript client, so every constraint expressed here is a
constraint the web and native clients get for free.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    PrivateAttr,
    field_validator,
    model_validator,
)

from toktok.core import person_names
from toktok.core.permissions import PlatformRole, can_register_as

ClientPlatform = Literal["web", "android", "ios"]

Phone = Annotated[str, Field(min_length=6, max_length=32)]
Department = Annotated[str, Field(max_length=64)]

# Length over composition rules: a 12-character passphrase beats an
# 8-character one with a symbol bolted on, and composition rules mostly
# teach people to write Password1!.
Password = Annotated[str, Field(min_length=10, max_length=128)]
DisplayName = Annotated[str, Field(min_length=1, max_length=120)]
#: Half a name. Both halves together must still fit `display_name`'s column,
#: which is why this is 60 and not 120 — see `person_names.MAX_HALF`.
NameHalf = Annotated[str, Field(min_length=1, max_length=person_names.MAX_HALF)]


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: Password
    #: Both halves, separately, because the second one has a job.
    #:
    #: A single `display_name` was enough while a name was only ever shown.
    #: It stopped being enough when two of them had to be told apart: "Hari"
    #: against an address book holding two Haris has nothing to choose with.
    #: The first name is what gets displayed; the full name is what makes
    #: "Hari Prasad" decisive. See `core/person_names.py`.
    first_name: NameHalf | None = None
    last_name: NameHalf | None = None
    #: The old single field, still accepted and split.
    #:
    #: Only so that a client one version behind can still create an account:
    #: `extra="forbid"` means dropping the field outright would turn every
    #: sign-up from the shipped build into a 422 about an unexpected key,
    #: until its update lands. Split by the same rule the migration uses, so
    #: there is one splitting rule and not two.
    #:
    #: Ignored when `first_name` is given.
    display_name: DisplayName | None = None

    #: Whether the two halves came from the person or out of a split.
    #:
    #: Recorded during validation rather than read back off
    #: `model_fields_set` afterwards, which is what this did and which was
    #: wrong in the quietest possible way: the validator *assigns*
    #: `first_name` when it splits a `display_name`, and assigning adds the
    #: field to `model_fields_set`. So every guessed name reported itself as
    #: typed, every account came out pre-confirmed, and the one-time prompt
    #: would have asked nobody anything.
    #:
    #: It decides whether an account starts out needing the "is this right?"
    #: prompt. Somebody who typed both halves has already answered it;
    #: somebody whose one string was cut at its first space has not been
    #: asked, and that is the same guess the migration makes.
    #: Private, so a client cannot send it. `extra="forbid"` refuses unknown
    #: keys but not known ones, and a declared field here would let a request
    #: assert that its own guess had been confirmed — which is the one claim
    #: in this schema nobody but the person is allowed to make.
    _names_are_theirs: bool = PrivateAttr(default=False)

    @property
    def names_are_theirs(self) -> bool:
        return self._names_are_theirs

    # Optional because an account is reachable by email alone, and because
    # every existing row predates this field. Where it is given it becomes a
    # search key for the admin dashboard and for voice recipient resolution.
    phone: Phone | None = None
    # Public registration offers employee roles only. `admin` is rejected
    # below rather than merely absent from the dropdown, because the dropdown
    # is not what stops a crafted request.
    role: PlatformRole | None = None
    department: Department | None = None
    preferred_language: str = "en-IN"
    platform: ClientPlatform = "web"

    @field_validator("role")
    @classmethod
    def refuse_privileged_roles(cls, value: PlatformRole | None) -> PlatformRole | None:
        """The rule that makes the admin surface hard to reach.

        Anyone can POST to /v1/auth/register with any body they like, so the
        check lives here and not in the web form. The first admin comes from
        the bootstrap command; every one after that from an existing admin.
        """
        if value is not None and not can_register_as(value):
            raise ValueError("That role cannot be chosen when signing up.")
        return value

    @field_validator("phone")
    @classmethod
    def normalise_phone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        # Spaces, dashes and brackets are how people type a number, not part
        # of it. Stored bare so two spellings of one number collide on the
        # unique index instead of becoming two accounts.
        cleaned = re.sub(r"[\s()\-.]", "", value.strip())
        if not cleaned:
            return None
        if not re.fullmatch(r"\+?\d{6,20}", cleaned):
            raise ValueError("That does not look like a phone number.")
        return cleaned

    @field_validator("department")
    @classmethod
    def strip_department(cls, value: str | None) -> str | None:
        cleaned = (value or "").strip()
        return cleaned or None

    @field_validator("email")
    @classmethod
    def normalise_email(cls, value: str) -> str:
        return value.strip().lower()

    @model_validator(mode="after")
    def settle_the_name(self) -> RegisterRequest:
        """Both halves, however they arrived.

        Three shapes reach this: the two halves (what the clients send now),
        one `display_name` (what the shipped build sends until its update
        lands), or neither, which is refused.

        A last name is required when the halves are given explicitly — the
        whole point of asking for two fields is to get two — but *not* when
        one string is being split, because "Madonna" has no second half and
        refusing it would lock an existing client's users out of signing up
        over a name they are entitled to.
        """
        # Captured first, before anything below assigns to `first_name` —
        # see the field's note.
        self._names_are_theirs = bool(self.first_name)
        if self.first_name:
            self.first_name = self.first_name.strip()
            self.last_name = (self.last_name or "").strip() or None
            if not self.first_name:
                raise ValueError("First name cannot be blank.")
            if not self.last_name:
                raise ValueError("Last name cannot be blank.")
        elif self.display_name:
            self.first_name, self.last_name = person_names.split_one_name(self.display_name)
            if not self.first_name:
                raise ValueError("Display name cannot be blank.")
        else:
            raise ValueError("Say your first and last name.")
        # A guess never renames anybody.
        #
        # Where the halves were typed, the display name is derived from them
        # and `display_name = first_name` is simply the rule. Where one
        # string was split, it is left exactly as given — because that split
        # is a guess, and the same guess made against the existing table
        # deliberately leaves `display_name` alone for precisely this reason:
        # nobody should open the app to find themselves renamed on the
        # strength of a cut at a space they have not been shown.
        #
        # The rename happens on confirmation, where `_rename` derives it. So
        # an unconfirmed account keeps the name it arrived with, and a
        # confirmed one gets the rule — which is the same promise the
        # migration makes, kept by the one path that could have broken it.
        if self.names_are_theirs:
            self.display_name = person_names.display_from(self.first_name, self.last_name)
        return self


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str
    platform: ClientPlatform = "web"

    @field_validator("email")
    @classmethod
    def normalise_email(cls, value: str) -> str:
        return value.strip().lower()


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Native clients send the token they hold. Web omits it and the server
    # reads the httpOnly cookie instead, so the browser's JavaScript never
    # touches a refresh token.
    refresh_token: str | None = None
    platform: ClientPlatform = "web"


class LogoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refresh_token: str | None = None
    # Sign out everywhere rather than just this device.
    all_sessions: bool = False


class UserSummary(BaseModel):
    id: str
    email: str | None
    display_name: str
    #: The two halves, and whether anybody has checked them.
    #:
    #: `names_confirmed_at` is null for every account the migration split out
    #: of a single `display_name`, and the client asks once while it is. On
    #: the session payload rather than behind a separate call because the
    #: client needs to know at launch — the prompt belongs at the start of a
    #: session, not the first time somebody wanders into Settings.
    first_name: str = ""
    last_name: str | None = None
    names_confirmed_at: dt.datetime | None = None
    avatar_url: str | None
    preferred_language: str
    platform_role: str
    department: str | None = None
    phone: str | None = None


class AuthSession(BaseModel):
    """What a client receives after registering, signing in, or refreshing."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    # Present only for native clients. For web this stays null and the token
    # is delivered as an httpOnly cookie.
    refresh_token: str | None = None
    user: UserSummary


class ForgotPasswordRequest(BaseModel):
    """ "I cannot sign in." The only thing the server needs is where to write.

    No password field, deliberately: somebody who knew their password would not
    be here, and accepting one would invite a client to send the old one.
    """

    model_config = ConfigDict(extra="forbid")

    email: EmailStr

    @field_validator("email")
    @classmethod
    def normalise_email(cls, value: str) -> str:
        """Lower-cased and trimmed, matching how registration stored it.

        Without this, "Abhilash@Example.com" looks like an address nobody has
        and the person is told nothing while quietly receiving nothing.
        """
        return value.strip().casefold()


class PasswordResetRequest(BaseModel):
    """Spend a reset link. Deliberately unauthenticated — the token is the
    credential, which is the whole point of being locked out."""

    model_config = ConfigDict(extra="forbid")

    token: Annotated[str, Field(min_length=16, max_length=256)]
    password: Password


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Required even though the caller is signed in: an unattended browser is
    # the ordinary way a session ends up in the wrong hands.
    current_password: Annotated[str, Field(min_length=1, max_length=128)]
    new_password: Password

"""Auth request and response shapes.

These become the TypeScript client, so every constraint expressed here is a
constraint the web and native clients get for free.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from toktok.core.permissions import PlatformRole, can_register_as

ClientPlatform = Literal["web", "android", "ios"]

Phone = Annotated[str, Field(min_length=6, max_length=32)]
Department = Annotated[str, Field(max_length=64)]

# Length over composition rules: a 12-character passphrase beats an
# 8-character one with a symbol bolted on, and composition rules mostly
# teach people to write Password1!.
Password = Annotated[str, Field(min_length=10, max_length=128)]
DisplayName = Annotated[str, Field(min_length=1, max_length=120)]


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: Password
    display_name: DisplayName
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

    @field_validator("display_name")
    @classmethod
    def strip_display_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Display name cannot be blank.")
        return cleaned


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

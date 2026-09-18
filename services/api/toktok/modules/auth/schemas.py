"""Auth request and response shapes.

These become the TypeScript client, so every constraint expressed here is a
constraint the web and native clients get for free.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

ClientPlatform = Literal["web", "android", "ios"]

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
    preferred_language: str = "en-IN"
    platform: ClientPlatform = "web"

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


class AuthSession(BaseModel):
    """What a client receives after registering, signing in, or refreshing."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    # Present only for native clients. For web this stays null and the token
    # is delivered as an httpOnly cookie.
    refresh_token: str | None = None
    user: UserSummary

"""Admin shapes.

What an administrator sees about a person: who they are, what they do, and
whether their account works. Deliberately *not* what they have said — there
is no field here that could carry a message, and none of these models is
built from one. Managing an organisation and reading its private
conversations are different powers, and this surface only grants the first.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from toktok.core.permissions import PlatformRole

Department = Annotated[str, Field(max_length=64)]
DisplayName = Annotated[str, Field(min_length=1, max_length=120)]


class AdminUser(BaseModel):
    """One account, as the dashboard lists it."""

    id: str
    email: str | None
    phone: str | None
    display_name: str
    avatar_url: str | None
    role: str
    department: str | None
    is_active: bool
    preferred_language: str
    timezone: str
    last_seen_at: dt.datetime | None
    created_at: dt.datetime
    # How many groups they belong to. Useful on the list, and cheap: one
    # grouped count rather than a query per row.
    group_count: int = 0


class AdminUserPage(BaseModel):
    """A page of accounts.

    Paged rather than returned whole: an organisation is not a screenful, and
    an endpoint that returns every user is one that gets slower every time
    somebody joins.
    """

    users: list[AdminUser]
    total: int
    limit: int
    offset: int


class UpdateUserRequest(BaseModel):
    """Every field optional: editing a department must not blank a phone."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    email: EmailStr | None = None
    phone: Annotated[str, Field(max_length=32)] | None = None
    role: PlatformRole | None = None
    department: Department | None = None
    is_active: bool | None = None

    @field_validator("email")
    @classmethod
    def normalise_email(cls, value: str | None) -> str | None:
        return value.strip().lower() if value else None

    @field_validator("department")
    @classmethod
    def strip_department(cls, value: str | None) -> str | None:
        cleaned = (value or "").strip()
        return cleaned or None


class AdminGroupMember(BaseModel):
    user_id: str
    display_name: str
    avatar_url: str | None
    role: Literal["owner", "admin", "member"]
    department: str | None


class AdminGroup(BaseModel):
    """A group, as the dashboard lists it.

    ``member_count`` and the member list are here; message contents are not.
    An admin manages who is in a room without being handed what was said in
    it.
    """

    id: str
    title: str
    description: str | None
    avatar_url: str | None
    member_count: int
    created_by_id: str | None
    created_at: dt.datetime
    last_message_at: dt.datetime | None
    members: list[AdminGroupMember] = []


class AdminGroupPage(BaseModel):
    groups: list[AdminGroup]
    total: int
    limit: int
    offset: int


class CreateGroupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, Field(min_length=1, max_length=160)]
    description: Annotated[str, Field(max_length=2000)] | None = None
    avatar_url: Annotated[str, Field(max_length=1024)] | None = None
    member_ids: Annotated[list[str], Field(max_length=500)] = []


class UpdateGroupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, Field(min_length=1, max_length=160)] | None = None
    description: Annotated[str, Field(max_length=2000)] | None = None
    avatar_url: Annotated[str, Field(max_length=1024)] | None = None


class GroupMembersRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_ids: Annotated[list[str], Field(min_length=1, max_length=500)]


class AdminStats(BaseModel):
    """The numbers the dashboard opens with."""

    total_users: int
    active_users: int
    inactive_users: int
    # Signed in within the last seven days. "Active" in the sense that
    # matters to somebody running the place, as opposed to `is_active`,
    # which only says the account was never switched off.
    recently_seen: int
    admins: int
    total_groups: int
    total_conversations: int
    # Accounts per role and per department, for the two breakdowns the
    # dashboard shows. Dictionaries rather than fixed fields so a new role or
    # department needs no schema change.
    by_role: dict[str, int]
    by_department: dict[str, int]


class TemporaryPassword(BaseModel):
    """Shown once, and only in this response.

    Passwords are stored as argon2 hashes, so there is no endpoint that can
    show it again. If the administrator loses it, they issue another.
    """

    password: str
    sessions_revoked: int
    # Said plainly so the dashboard can say it to the admin, who has to say
    # it to the person.
    advice: str = "Pass this on, and ask them to change it after signing in."


class ResetLink(BaseModel):
    """A single-use link the person opens to choose their own password."""

    url: str
    token: str
    expires_at: dt.datetime
    advice: str = "Single use. Anyone holding this link can set the password."

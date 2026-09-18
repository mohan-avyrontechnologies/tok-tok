"""Who may do what.

Pure predicates over plain enums and ids. No database session, no request:
every call site loads the membership it needs and asks these functions. That
keeps authorisation decisions testable without a database, and keeps them in
one file rather than scattered through routers.
"""

from __future__ import annotations

from enum import StrEnum


class ConversationRole(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"


class PlatformRole(StrEnum):
    USER = "user"
    ADMIN = "admin"
    SUPER_ADMIN = "super_admin"


_CONVERSATION_RANK: dict[ConversationRole, int] = {
    ConversationRole.MEMBER: 0,
    ConversationRole.ADMIN: 1,
    ConversationRole.OWNER: 2,
}

_PLATFORM_RANK: dict[PlatformRole, int] = {
    PlatformRole.USER: 0,
    PlatformRole.ADMIN: 1,
    PlatformRole.SUPER_ADMIN: 2,
}


def conversation_role_at_least(role: ConversationRole, minimum: ConversationRole) -> bool:
    return _CONVERSATION_RANK[role] >= _CONVERSATION_RANK[minimum]


def platform_role_at_least(role: PlatformRole, minimum: PlatformRole) -> bool:
    return _PLATFORM_RANK[role] >= _PLATFORM_RANK[minimum]


def can_post_message(role: ConversationRole | None) -> bool:
    return role is not None


def can_edit_message(*, actor_id: str, author_id: str) -> bool:
    """Only the author edits their own words — an admin may delete, never rewrite."""
    return actor_id == author_id


def can_delete_message(*, actor_id: str, author_id: str, role: ConversationRole | None) -> bool:
    if actor_id == author_id:
        return True
    return role is not None and conversation_role_at_least(role, ConversationRole.ADMIN)


def can_manage_members(role: ConversationRole | None) -> bool:
    return role is not None and conversation_role_at_least(role, ConversationRole.ADMIN)


def can_delete_conversation(role: ConversationRole | None) -> bool:
    return role is ConversationRole.OWNER


def can_route_to_conversation(role: ConversationRole | None) -> bool:
    """Whether AI voice routing may target a conversation on the user's behalf.

    Same rule as posting by hand: the resolver must never reach somewhere the
    speaker could not already have sent a message themselves.
    """
    return can_post_message(role)

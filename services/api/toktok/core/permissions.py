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


# ---------------------------------------------------------------------------
# Groups
# ---------------------------------------------------------------------------
def can_rename_conversation(role: ConversationRole | None) -> bool:
    return can_manage_members(role)


def can_create_invite(role: ConversationRole | None) -> bool:
    return can_manage_members(role)


def can_add_members(role: ConversationRole | None) -> bool:
    return can_manage_members(role)


def can_remove_member(
    *,
    actor_role: ConversationRole | None,
    target_role: ConversationRole | None,
    is_self: bool,
) -> bool:
    """Who may remove whom.

    Leaving is always allowed — nobody is trapped in a group.

    Otherwise the actor must outrank the target *strictly*. Equal rank is
    refused on purpose: two admins who can each remove the other turns a
    disagreement into a race, and an admin removing the owner would leave the
    group with nobody able to manage it.
    """
    if is_self:
        return True
    if actor_role is None or target_role is None:
        return False
    if not can_manage_members(actor_role):
        return False
    return _CONVERSATION_RANK[actor_role] > _CONVERSATION_RANK[target_role]


def can_change_role(
    *,
    actor_role: ConversationRole | None,
    target_is_self: bool,
    new_role: ConversationRole,
) -> bool:
    """Only the owner hands out roles.

    An admin promoting another admin would let admins multiply without the
    owner's involvement. The owner cannot change their own role either: that
    is a transfer of ownership, which is a separate, deliberate action.
    """
    if actor_role is not ConversationRole.OWNER:
        return False
    if target_is_self:
        return False
    # Ownership moves by transfer, not by assignment to someone else.
    return new_role is not ConversationRole.OWNER


def can_transfer_ownership(role: ConversationRole | None) -> bool:
    return role is ConversationRole.OWNER


def successor_role_order() -> list[ConversationRole]:
    """Who inherits a group when the owner leaves.

    A group whose owner walks away must not become unmanageable, so ownership
    passes rather than disappearing: an admin first, then the longest-standing
    member. The caller breaks ties by join date.
    """
    return [ConversationRole.ADMIN, ConversationRole.MEMBER]

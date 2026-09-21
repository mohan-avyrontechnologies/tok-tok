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
    """What someone is in the organisation, and what that lets them do.

    One axis, not two. The job roles and the privileged ones share a column
    because the admin edits a single "Role" control, and because a second
    field would mean two places to look when answering "may this person do
    that" — which is how a check gets missed.

    Everything below ``ADMIN`` ranks equal: a manager has no more platform
    privilege than a developer. The hierarchy here is about *administering
    Tok-Tok*, not about seniority at work, and conflating the two would
    quietly hand the org chart the keys to the admin dashboard.
    """

    # The default for accounts that predate roles, and the fallback when a
    # registration names nothing. Kept rather than migrated away so no
    # existing row has to change meaning.
    USER = "user"

    # --- employee roles: descriptive, unprivileged -------------------------
    DEVELOPER = "developer"
    EMPLOYEE = "employee"
    HR = "hr"
    MANAGER = "manager"

    # --- privileged ---------------------------------------------------------
    ADMIN = "admin"
    SUPER_ADMIN = "super_admin"


# Roles a person may hold without being able to administer anything. This is
# the list public registration is allowed to offer, and adding a new employee
# role is one entry here plus one in the enum — nothing else.
EMPLOYEE_ROLES: tuple[PlatformRole, ...] = (
    PlatformRole.DEVELOPER,
    PlatformRole.EMPLOYEE,
    PlatformRole.HR,
    PlatformRole.MANAGER,
)


_CONVERSATION_RANK: dict[ConversationRole, int] = {
    ConversationRole.MEMBER: 0,
    ConversationRole.ADMIN: 1,
    ConversationRole.OWNER: 2,
}

# Every employee role ranks zero: they describe a job, not a privilege level.
# Only the last two carry authority, which is what keeps
# `platform_role_at_least(role, ADMIN)` a complete answer to "may they reach
# the admin surface".
_PLATFORM_RANK: dict[PlatformRole, int] = {
    PlatformRole.USER: 0,
    PlatformRole.DEVELOPER: 0,
    PlatformRole.EMPLOYEE: 0,
    PlatformRole.HR: 0,
    PlatformRole.MANAGER: 0,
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


# ---------------------------------------------------------------------------
# Platform administration
# ---------------------------------------------------------------------------
def parse_platform_role(value: str | None) -> PlatformRole:
    """Read a stored role, falling back to the unprivileged default.

    A row carrying a role this build no longer knows reads as ``USER`` rather
    than raising. Failing closed matters more than failing loudly here: the
    alternative is a rolled-back deploy turning every request into a 500, and
    the safe reading of an unrecognised role is "no privileges".
    """
    try:
        return PlatformRole(value or PlatformRole.USER)
    except ValueError:
        return PlatformRole.USER


def is_platform_admin(role: PlatformRole | str | None) -> bool:
    """The single question the admin surface asks."""
    resolved = role if isinstance(role, PlatformRole) else parse_platform_role(role)
    return platform_role_at_least(resolved, PlatformRole.ADMIN)


def can_register_as(role: PlatformRole) -> bool:
    """Whether public registration may hand out this role.

    Admin is deliberately not obtainable by signing up. The first admin is
    made by the bootstrap command, and every one after that by an existing
    admin — so the only path to privilege runs through someone who already
    has it.
    """
    return role in EMPLOYEE_ROLES


def can_assign_role(*, actor: PlatformRole, target_is_self: bool, new_role: PlatformRole) -> bool:
    """Whether ``actor`` may set somebody's role to ``new_role``.

    Two refusals carry the weight here:

    - **Nobody edits their own role.** Not to promote, which is the attack,
      and not to demote, which would let the last admin lock everyone out of
      the dashboard by accident. Changing your own standing is somebody
      else's decision.
    - **Nobody grants what they do not hold.** An admin cannot mint a
      super-admin, because that is how one compromised admin account becomes
      permanent. Only a super-admin can.
    """
    if not is_platform_admin(actor):
        return False
    if target_is_self:
        return False
    if new_role is PlatformRole.SUPER_ADMIN:
        return actor is PlatformRole.SUPER_ADMIN
    return True


def can_manage_users(role: PlatformRole | str | None) -> bool:
    return is_platform_admin(role)


def can_manage_any_group(role: PlatformRole | str | None) -> bool:
    """Admins manage groups they are not members of.

    Ordinary group permissions are membership-based — `can_manage_members`
    and friends — and that stays true for everyone else. This is the one
    override, and it is why the admin routes are separate from the group
    routes rather than being the same endpoint with a wider check.
    """
    return is_platform_admin(role)

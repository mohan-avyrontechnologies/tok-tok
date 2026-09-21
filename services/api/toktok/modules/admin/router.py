"""Admin module — user management, roles, departments and group oversight.

Every route here depends on ``CurrentAdmin``, which rejects the request
before a handler runs. That is the whole authorisation story for this
surface: it is a property of the route, not a check a handler performs and a
later handler forgets. A route added to this file without that dependency
would not compile into anything usable — it has no way to reach the actor.

The web dashboard is the first consumer. Nothing here is web-specific, so
Android can use the same endpoints when it needs them.

What is deliberately absent: any endpoint that returns message contents.
Administering an organisation and reading its conversations are different
powers, and the second one is not granted by being an admin.
"""

from __future__ import annotations

import re
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from toktok.api.deps import CurrentAdmin, DbSession, SettingsDep, SioDep
from toktok.config import Settings
from toktok.core.permissions import EMPLOYEE_ROLES, PlatformRole
from toktok.modules.admin.credentials import CredentialService
from toktok.modules.admin.schemas import (
    AdminGroup,
    AdminGroupPage,
    AdminStats,
    AdminUser,
    AdminUserPage,
    CreateGroupRequest,
    GroupMembersRequest,
    ResetLink,
    TemporaryPassword,
    UpdateGroupRequest,
    UpdateUserRequest,
)
from toktok.modules.admin.service import DEFAULT_LIMIT, MAX_LIMIT, AdminService
from toktok.realtime.broadcast import broadcast_conversation_created

router = APIRouter(prefix="/admin", tags=["admin"])


def _service(db: DbSession) -> AdminService:
    return AdminService(db)


ServiceDep = Annotated[AdminService, Depends(_service)]


@router.get("/roles", summary="Roles this deployment knows about")
async def list_roles(_: CurrentAdmin) -> dict[str, list[str]]:
    """What the role dropdown should offer.

    Served rather than hardcoded in the client so adding a role is a backend
    change alone — the dashboard picks it up without being redeployed, and
    the two can never disagree about what is assignable.
    """
    return {
        "assignable": [r.value for r in PlatformRole],
        "employee": [r.value for r in EMPLOYEE_ROLES],
    }


@router.get("/stats", response_model=AdminStats, summary="Application statistics")
async def stats(service: ServiceDep, _: CurrentAdmin) -> AdminStats:
    return await service.stats()


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------
@router.get("/users", response_model=AdminUserPage, summary="Search and filter accounts")
async def list_users(
    service: ServiceDep,
    _: CurrentAdmin,
    search: Annotated[str | None, Query(max_length=120)] = None,
    role: Annotated[str | None, Query(max_length=16)] = None,
    department: Annotated[str | None, Query(max_length=64)] = None,
    is_active: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminUserPage:
    """One search box over name, email, phone and department.

    Four fields rather than name alone, because an administrator looking for
    somebody has whichever handle they happen to have.
    """
    users, total = await service.list_users(
        search=search,
        role=role,
        department=department,
        is_active=is_active,
        limit=limit,
        offset=offset,
    )
    return AdminUserPage(users=users, total=total, limit=limit, offset=offset)


@router.get("/users/{user_id}", response_model=AdminUser, summary="One account")
async def get_user(user_id: str, service: ServiceDep, _: CurrentAdmin) -> AdminUser:
    return await service.get_user(user_id)


@router.patch("/users/{user_id}", response_model=AdminUser, summary="Edit an account")
async def update_user(
    user_id: str,
    body: UpdateUserRequest,
    service: ServiceDep,
    admin: CurrentAdmin,
) -> AdminUser:
    """Change details, role, department, or whether the account works.

    The actor is passed through rather than just their id, because the rules
    that matter are about *them*: nobody edits their own role or switches off
    their own account, and nobody grants a role above their own.
    """
    return await service.update_user(actor=admin, user_id=user_id, changes=body)


# ---------------------------------------------------------------------------
# Groups
# ---------------------------------------------------------------------------
@router.get("/groups", response_model=AdminGroupPage, summary="All groups")
async def list_groups(
    service: ServiceDep,
    _: CurrentAdmin,
    search: Annotated[str | None, Query(max_length=160)] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminGroupPage:
    groups, total = await service.list_groups(search=search, limit=limit, offset=offset)
    return AdminGroupPage(groups=groups, total=total, limit=limit, offset=offset)


@router.get("/groups/{conversation_id}", response_model=AdminGroup, summary="One group")
async def get_group(conversation_id: str, service: ServiceDep, _: CurrentAdmin) -> AdminGroup:
    return await service.get_group(conversation_id)


@router.post(
    "/groups",
    response_model=AdminGroup,
    status_code=status.HTTP_201_CREATED,
    summary="Create a group",
)
async def create_group(
    body: CreateGroupRequest,
    service: ServiceDep,
    sio: SioDep,
    admin: CurrentAdmin,
) -> AdminGroup:
    """Create an ordinary Tok-Tok group.

    Same table and same service normal users use, so it is a real group the
    moment it exists. The members' clients are told through the usual
    ``conversation:created`` event — without that they would not join the
    room and the first message would not arrive until a reload.
    """
    group, member_ids = await service.create_group(
        actor=admin,
        title=body.title,
        description=body.description,
        avatar_url=body.avatar_url,
        member_ids=body.member_ids,
    )
    await broadcast_conversation_created(
        sio,
        conversation_id=group.id,
        created_by=admin.id,
        member_ids=[*member_ids, admin.id],
    )
    return group


@router.patch("/groups/{conversation_id}", response_model=AdminGroup, summary="Edit a group")
async def update_group(
    conversation_id: str,
    body: UpdateGroupRequest,
    service: ServiceDep,
    admin: CurrentAdmin,
) -> AdminGroup:
    return await service.update_group(
        actor=admin,
        conversation_id=conversation_id,
        title=body.title,
        description=body.description,
        avatar_url=body.avatar_url,
    )


@router.post(
    "/groups/{conversation_id}/members", response_model=AdminGroup, summary="Add people to a group"
)
async def add_members(
    conversation_id: str,
    body: GroupMembersRequest,
    service: ServiceDep,
    sio: SioDep,
    admin: CurrentAdmin,
) -> AdminGroup:
    group, added = await service.add_members(
        actor=admin, conversation_id=conversation_id, user_ids=body.user_ids
    )
    if added:
        # Their clients have never seen this conversation, so they need the
        # same event a new group raises or they will not join its room.
        await broadcast_conversation_created(
            sio, conversation_id=conversation_id, created_by=admin.id, member_ids=added
        )
    return group


@router.delete(
    "/groups/{conversation_id}/members/{user_id}",
    response_model=AdminGroup,
    summary="Remove somebody from a group",
)
async def remove_member(
    conversation_id: str,
    user_id: str,
    service: ServiceDep,
    admin: CurrentAdmin,
) -> AdminGroup:
    return await service.remove_member(
        actor=admin, conversation_id=conversation_id, user_id=user_id
    )


@router.delete(
    "/groups/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Archive a group",
)
async def archive_group(conversation_id: str, service: ServiceDep, admin: CurrentAdmin) -> None:
    await service.archive_group(actor=admin, conversation_id=conversation_id)


# ---------------------------------------------------------------------------
# Credentials
# ---------------------------------------------------------------------------
@router.post(
    "/users/{user_id}/reset-link",
    response_model=ResetLink,
    status_code=status.HTTP_201_CREATED,
    summary="Create a single-use link for somebody to set their own password",
)
async def create_reset_link(
    user_id: str,
    request: Request,
    db: DbSession,
    settings: SettingsDep,
    admin: CurrentAdmin,
) -> ResetLink:
    """The one to reach for.

    The person chooses their own password, so it is never spoken aloud and
    never ends up in a chat log. The raw token exists only in this response
    and in the URL — the database keeps a hash, so the link cannot be
    recovered from a backup.
    """
    token, expires_at = await CredentialService(db).issue_reset_link(actor=admin, user_id=user_id)

    return ResetLink(
        url=f"{web_origin(request, settings)}/reset-password?token={token}",
        token=token,
        expires_at=expires_at,
    )


def web_origin(request: Request, settings: Settings) -> str:
    """Which front end to build the link for.

    The admin's own browser is the best evidence available: whoever is
    clicking the button is looking at the front end the recipient will use,
    and in development Next.js moves to :3001 whenever :3000 is taken —
    a link hard-coded to the configured origin would then point at nothing.

    Only honoured when the origin is one CORS would already have accepted,
    which is the same check the middleware makes. Without that, a forged
    ``Origin`` header would decide where an admin's reset links point, and
    the header is attacker-controlled.
    """
    origin = request.headers.get("origin")
    if origin and (
        origin in settings.cors_origins
        or (
            settings.cors_origin_regex
            and re.fullmatch(settings.cors_origin_regex, origin) is not None
        )
    ):
        return origin
    if settings.cors_origins:
        return settings.cors_origins[0]
    return str(request.base_url).rstrip("/")


@router.post(
    "/users/{user_id}/temporary-password",
    response_model=TemporaryPassword,
    status_code=status.HTTP_201_CREATED,
    summary="Replace somebody's password with one you can pass on",
)
async def issue_temporary_password(
    user_id: str, db: DbSession, admin: CurrentAdmin
) -> TemporaryPassword:
    """For when a link cannot be delivered.

    Words rather than symbols, because this gets read over a phone. Returned
    exactly once: there is no endpoint that can show it again, since what is
    stored is an argon2 hash.
    """
    password, revoked = await CredentialService(db).issue_temporary_password(
        actor=admin, user_id=user_id
    )
    return TemporaryPassword(password=password, sessions_revoked=revoked)

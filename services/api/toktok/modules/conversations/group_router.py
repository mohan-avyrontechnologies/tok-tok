"""Group endpoints.

Membership changes broadcast twice, on purpose:

- ``conversation:created`` to each affected member's personal room, so devices
  that are already online join (or leave) the group's room. Sockets join their
  rooms at connect time, so a group created afterwards is invisible to them
  otherwise.
- the system message through the ordinary ``message:new`` path, so the change
  appears in the timeline for everyone already in the room.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field

from toktok.api.deps import CurrentUserId, DbSession, SioDep
from toktok.core.permissions import ConversationRole
from toktok.modules.conversations.groups import GroupService
from toktok.modules.conversations.schemas import ConversationSummary
from toktok.modules.messages.service import MessageService
from toktok.realtime.broadcast import broadcast_conversation_created, broadcast_message_new

router = APIRouter(prefix="/groups", tags=["groups"])


def _service(db: DbSession) -> GroupService:
    return GroupService(db)


ServiceDep = Annotated[GroupService, Depends(_service)]

Title = Annotated[str, Field(min_length=1, max_length=160)]


class CreateGroupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Title
    member_ids: Annotated[list[str], Field(max_length=255)] = Field(default_factory=list)


class RenameGroupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Title


class AddMembersRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    member_ids: Annotated[list[str], Field(min_length=1, max_length=255)]


class ChangeRoleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # "owner" is absent deliberately: ownership moves by transfer, which is a
    # separate endpoint so it cannot happen by accident.
    role: ConversationRole = ConversationRole.MEMBER


class MuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # null un-mutes.
    muted_until: dt.datetime | None = None


class CreateInviteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expires_in_hours: Annotated[int, Field(ge=1, le=24 * 30)] | None = 168
    max_uses: Annotated[int, Field(ge=1, le=1000)] | None = None


class InviteOut(BaseModel):
    id: str
    code: str
    conversation_id: str
    expires_at: dt.datetime | None
    max_uses: int | None
    uses: int


class JoinByInviteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str


async def _announce(
    sio: SioDep, *, conversation_id: str, actor_id: str, member_ids: list[str]
) -> None:
    await broadcast_conversation_created(
        sio,
        conversation_id=conversation_id,
        created_by=actor_id,
        member_ids=member_ids,
    )


async def _push_latest_system_message(
    sio: SioDep, db: DbSession, conversation_id: str, actor_id: str
) -> None:
    """Deliver the system message we just wrote to everyone in the room."""
    page = await MessageService(db).history(
        conversation_id=conversation_id, user_id=actor_id, limit=1
    )
    if page.messages:
        await broadcast_message_new(sio, page.messages[-1])


@router.post(
    "",
    response_model=ConversationSummary,
    status_code=status.HTTP_201_CREATED,
    summary="Create a group",
)
async def create_group(
    body: CreateGroupRequest,
    service: ServiceDep,
    db: DbSession,
    user_id: CurrentUserId,
    sio: SioDep,
) -> ConversationSummary:
    conversation, member_ids = await service.create(
        creator_id=user_id, title=body.title, member_ids=body.member_ids
    )
    await _announce(sio, conversation_id=conversation.id, actor_id=user_id, member_ids=member_ids)
    return conversation


@router.patch("/{conversation_id}", response_model=ConversationSummary, summary="Rename a group")
async def rename_group(
    conversation_id: str,
    body: RenameGroupRequest,
    service: ServiceDep,
    db: DbSession,
    user_id: CurrentUserId,
    sio: SioDep,
) -> ConversationSummary:
    conversation = await service.rename(
        conversation_id=conversation_id, actor_id=user_id, title=body.title
    )
    await _push_latest_system_message(sio, db, conversation_id, user_id)
    return conversation


@router.post(
    "/{conversation_id}/members",
    response_model=ConversationSummary,
    summary="Add people to a group",
)
async def add_members(
    conversation_id: str,
    body: AddMembersRequest,
    service: ServiceDep,
    db: DbSession,
    user_id: CurrentUserId,
    sio: SioDep,
) -> ConversationSummary:
    conversation, added = await service.add_members(
        conversation_id=conversation_id, actor_id=user_id, member_ids=body.member_ids
    )
    if added:
        # Only the new arrivals need telling to join; everyone else is already
        # in the room and gets the system message below.
        await _announce(sio, conversation_id=conversation_id, actor_id=user_id, member_ids=added)
        await _push_latest_system_message(sio, db, conversation_id, user_id)
    return conversation


@router.delete(
    "/{conversation_id}/members/{member_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove someone, or leave the group yourself",
)
async def remove_member(
    conversation_id: str,
    member_id: str,
    service: ServiceDep,
    db: DbSession,
    user_id: CurrentUserId,
    sio: SioDep,
) -> None:
    remaining = await service.remove_member(
        conversation_id=conversation_id, actor_id=user_id, target_id=member_id
    )
    if remaining:
        # Read the system message as someone still in the group: the person who
        # just left can no longer see the conversation.
        await _push_latest_system_message(sio, db, conversation_id, remaining[0])


@router.patch(
    "/{conversation_id}/members/{member_id}",
    response_model=ConversationSummary,
    summary="Make someone an admin, or take it away",
)
async def change_role(
    conversation_id: str,
    member_id: str,
    body: ChangeRoleRequest,
    service: ServiceDep,
    db: DbSession,
    user_id: CurrentUserId,
    sio: SioDep,
) -> ConversationSummary:
    conversation = await service.change_role(
        conversation_id=conversation_id,
        actor_id=user_id,
        target_id=member_id,
        new_role=body.role,
    )
    await _push_latest_system_message(sio, db, conversation_id, user_id)
    return conversation


@router.post(
    "/{conversation_id}/transfer/{member_id}",
    response_model=ConversationSummary,
    summary="Hand the group over to someone else",
)
async def transfer_ownership(
    conversation_id: str,
    member_id: str,
    service: ServiceDep,
    db: DbSession,
    user_id: CurrentUserId,
    sio: SioDep,
) -> ConversationSummary:
    conversation = await service.transfer_ownership(
        conversation_id=conversation_id, actor_id=user_id, target_id=member_id
    )
    await _push_latest_system_message(sio, db, conversation_id, user_id)
    return conversation


@router.post(
    "/{conversation_id}/mute", response_model=ConversationSummary, summary="Mute, or unmute"
)
async def set_muted(
    conversation_id: str,
    body: MuteRequest,
    service: ServiceDep,
    user_id: CurrentUserId,
) -> ConversationSummary:
    return await service.set_muted(
        conversation_id=conversation_id, user_id=user_id, until=body.muted_until
    )


@router.delete(
    "/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a group"
)
async def delete_group(conversation_id: str, service: ServiceDep, user_id: CurrentUserId) -> None:
    await service.delete(conversation_id=conversation_id, actor_id=user_id)


@router.post(
    "/{conversation_id}/invites",
    response_model=InviteOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a shareable invite link",
)
async def create_invite(
    conversation_id: str,
    body: CreateInviteRequest,
    service: ServiceDep,
    user_id: CurrentUserId,
) -> InviteOut:
    invite = await service.create_invite(
        conversation_id=conversation_id,
        actor_id=user_id,
        expires_in_hours=body.expires_in_hours,
        max_uses=body.max_uses,
    )
    return InviteOut(
        id=invite.id,
        code=invite.code,
        conversation_id=invite.conversation_id,
        expires_at=invite.expires_at,
        max_uses=invite.max_uses,
        uses=invite.uses,
    )


@router.delete(
    "/invites/{invite_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke an invite link",
)
async def revoke_invite(invite_id: str, service: ServiceDep, user_id: CurrentUserId) -> None:
    await service.revoke_invite(invite_id=invite_id, actor_id=user_id)


@router.post("/join", response_model=ConversationSummary, summary="Join a group by invite code")
async def join_by_invite(
    body: JoinByInviteRequest,
    service: ServiceDep,
    db: DbSession,
    user_id: CurrentUserId,
    sio: SioDep,
) -> ConversationSummary:
    conversation, member_ids, joined = await service.join_by_invite(code=body.code, user_id=user_id)
    if joined:
        await _announce(
            sio, conversation_id=conversation.id, actor_id=user_id, member_ids=member_ids
        )
        await _push_latest_system_message(sio, db, conversation.id, user_id)
    return conversation

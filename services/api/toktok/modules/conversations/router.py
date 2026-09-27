"""Conversations module — direct and group threads, membership, read state.

Group creation arrives in P3; P2 covers the direct case and the read/archive
state that both share.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field

from toktok.api.deps import CurrentUserId, DbSession, SioDep
from toktok.modules.conversations.schemas import (
    AssistSetting,
    ConversationListResponse,
    ConversationSummary,
    OpenDirectRequest,
)
from toktok.modules.conversations.service import ConversationService
from toktok.realtime.broadcast import broadcast_conversation_created

router = APIRouter(prefix="/conversations", tags=["conversations"])


def _service(db: DbSession) -> ConversationService:
    return ConversationService(db)


ServiceDep = Annotated[ConversationService, Depends(_service)]


class MarkReadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    last_read_seq: int = Field(ge=0)


class MarkReadResponse(BaseModel):
    conversation_id: str
    last_read_seq: int


class ArchiveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    archived: bool


@router.get("", response_model=ConversationListResponse, summary="Your conversations")
async def list_conversations(
    service: ServiceDep, user_id: CurrentUserId
) -> ConversationListResponse:
    return ConversationListResponse(conversations=await service.list_for(user_id))


@router.post(
    "/direct",
    response_model=ConversationSummary,
    status_code=status.HTTP_200_OK,
    summary="Open the conversation with one person, creating it if needed",
)
async def open_direct(
    body: OpenDirectRequest, service: ServiceDep, user_id: CurrentUserId, sio: SioDep
) -> ConversationSummary:
    # 200 rather than 201: the caller asked to open a conversation, and whether
    # this is the first time is an implementation detail they should not have
    # to branch on.
    conversation, created = await service.open_direct(user_id, body.user_id)
    if created:
        # Everyone already online needs to join the new room, or the first
        # message will not reach them until they reload.
        await broadcast_conversation_created(
            sio,
            conversation_id=conversation.id,
            created_by=user_id,
            member_ids=[m.user_id for m in conversation.members],
        )
    return conversation


@router.get("/{conversation_id}", response_model=ConversationSummary, summary="One conversation")
async def get_conversation(
    conversation_id: str, service: ServiceDep, user_id: CurrentUserId
) -> ConversationSummary:
    return await service.summary(conversation_id, user_id)


@router.post(
    "/{conversation_id}/read",
    response_model=MarkReadResponse,
    summary="Advance your read position",
)
async def mark_read(
    conversation_id: str,
    body: MarkReadRequest,
    service: ServiceDep,
    user_id: CurrentUserId,
) -> MarkReadResponse:
    seq = await service.mark_read(conversation_id, user_id, body.last_read_seq)
    return MarkReadResponse(conversation_id=conversation_id, last_read_seq=seq)


@router.post(
    "/{conversation_id}/archive",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Archive or unarchive, for you only",
)
async def set_archived(
    conversation_id: str,
    body: ArchiveRequest,
    service: ServiceDep,
    user_id: CurrentUserId,
) -> None:
    await service.set_archived(conversation_id, user_id, body.archived)


@router.put(
    "/{conversation_id}/assist",
    response_model=ConversationSummary,
    summary="Whether Tok-Tok reads this conversation",
)
async def set_assist(
    conversation_id: str,
    body: AssistSetting,
    service: ServiceDep,
    user_id: CurrentUserId,
) -> ConversationSummary:
    """Turn commitment reading on or off for one conversation.

    `enabled: null` is not "off" — it restores the default for the kind of
    conversation this is, which is on for a direct chat and off for a group.
    Somebody who switches it off and later changes their mind can get back
    to "whatever the product decides" instead of being stuck with a choice
    they made once.

    The setting belongs to the conversation rather than to the member who
    changed it. What is being decided is whether these *messages* are read,
    and a per-person version would mean one person's words being read
    because somebody else preferred it that way.
    """
    await service.set_assist(conversation_id=conversation_id, user_id=user_id, enabled=body.enabled)
    return await service.summary(conversation_id, user_id)

"""Messages module — send, sync, edit, delete.

Every mutation here also broadcasts, so a message sent over HTTP reaches other
devices on the socket immediately. That matters for more than tidiness: the
web app sends over the socket when connected and falls back to HTTP when it
is not, and both paths must look identical to everyone else in the room.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from toktok.api.deps import CurrentUserId, DbSession, SettingsDep, SioDep
from toktok.jobs import PUSH_MESSAGE, READ_FOR_COMMITMENTS, enqueue
from toktok.modules.media.service import MediaService
from toktok.modules.messages.schemas import (
    EditMessageRequest,
    MessageOut,
    MessagePage,
    SendMessageRequest,
)
from toktok.modules.messages.service import MessageService
from toktok.providers.interfaces import StorageProvider
from toktok.providers.registry import get_storage_provider
from toktok.realtime.broadcast import broadcast_message_new, broadcast_message_updated

router = APIRouter(tags=["messages"])


StorageDep = Annotated[StorageProvider, Depends(get_storage_provider)]


def _service(db: DbSession, settings: SettingsDep, storage: StorageDep) -> MessageService:
    return MessageService(db, MediaService(db, settings, storage))


ServiceDep = Annotated[MessageService, Depends(_service)]


@router.get(
    "/conversations/{conversation_id}/messages",
    response_model=MessagePage,
    summary="History, or everything missed since a sequence number",
)
async def list_messages(
    conversation_id: str,
    service: ServiceDep,
    user_id: CurrentUserId,
    after_seq: Annotated[
        int | None,
        Query(ge=0, description="Everything after this sequence, oldest first. Reconnect path."),
    ] = None,
    before_seq: Annotated[
        int | None,
        Query(ge=0, description="The page above this sequence. Scrollback path."),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> MessagePage:
    return await service.history(
        conversation_id=conversation_id,
        user_id=user_id,
        after_seq=after_seq,
        before_seq=before_seq,
        limit=limit,
    )


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=MessageOut,
    status_code=status.HTTP_201_CREATED,
    summary="Send a message",
)
async def send_message(
    conversation_id: str,
    body: SendMessageRequest,
    service: ServiceDep,
    user_id: CurrentUserId,
    sio: SioDep,
) -> MessageOut:
    message, created = await service.send(
        conversation_id=conversation_id,
        sender_id=user_id,
        message_id=body.id,
        body=body.body,
        message_type=body.type,
        reply_to_id=body.reply_to_id,
        attachments=body.attachments,
        voice=body.voice,
    )
    if created:
        # Only on first creation. Re-broadcasting an idempotent retry would
        # show the message twice on every other device — and re-notifying one
        # would buzz a phone for a message it already has.
        await broadcast_message_new(sio, message)
        await enqueue(PUSH_MESSAGE, message.id)
        # A separate job from the push, not part of it: reading a message
        # for commitments is a model call, and nobody should wait longer
        # for their notification because somebody else made a promise.
        await enqueue(READ_FOR_COMMITMENTS, message.id)
    return message


@router.patch("/messages/{message_id}", response_model=MessageOut, summary="Edit a message")
async def edit_message(
    message_id: str,
    body: EditMessageRequest,
    service: ServiceDep,
    user_id: CurrentUserId,
    sio: SioDep,
) -> MessageOut:
    message = await service.edit(message_id=message_id, user_id=user_id, body=body.body)
    await broadcast_message_updated(sio, message)
    return message


@router.delete("/messages/{message_id}", response_model=MessageOut, summary="Delete a message")
async def delete_message(
    message_id: str,
    service: ServiceDep,
    user_id: CurrentUserId,
    sio: SioDep,
) -> MessageOut:
    message = await service.delete(message_id=message_id, user_id=user_id)
    await broadcast_message_updated(sio, message)
    return message

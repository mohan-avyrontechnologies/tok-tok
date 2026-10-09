"""Media module — uploads and downloads.

Bytes never pass through this API. Uploads go client to storage with a
presigned POST; downloads go storage to client with a presigned GET. The API
only decides *whether* and hands out short-lived permission.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status

from toktok.api.deps import CurrentUserId, DbSession, SettingsDep
from toktok.api.rate_limit import upload_ticket_rate_limit
from toktok.modules.media.schemas import DownloadUrl, UploadTicket, UploadTicketRequest
from toktok.modules.media.service import MediaService
from toktok.providers.interfaces import StorageProvider
from toktok.providers.registry import get_storage_provider

router = APIRouter(prefix="/media", tags=["media"])

StorageDep = Annotated[StorageProvider, Depends(get_storage_provider)]


def _service(db: DbSession, settings: SettingsDep, storage: StorageDep) -> MediaService:
    return MediaService(db, settings, storage)


ServiceDep = Annotated[MediaService, Depends(_service)]


@router.post(
    "/conversations/{conversation_id}/uploads",
    dependencies=[Depends(upload_ticket_rate_limit)],
    response_model=UploadTicket,
    status_code=status.HTTP_201_CREATED,
    summary="Get a ticket to upload a file straight to storage",
)
async def create_upload_ticket(
    conversation_id: str,
    body: UploadTicketRequest,
    service: ServiceDep,
    user_id: CurrentUserId,
) -> UploadTicket:
    return await service.create_ticket(
        conversation_id=conversation_id,
        user_id=user_id,
        mime_type=body.mime_type,
        size_bytes=body.size_bytes,
    )


@router.get(
    "/attachments/{attachment_id}/url",
    response_model=DownloadUrl,
    summary="A short-lived link to download a file",
)
async def download_url(
    attachment_id: str,
    service: ServiceDep,
    settings: SettingsDep,
    user_id: CurrentUserId,
    variant: Annotated[
        Literal["original", "thumbnail"],
        Query(description="Thumbnails fall back to the original until the worker has run."),
    ] = "original",
) -> DownloadUrl:
    url = await service.download_url(attachment_id=attachment_id, user_id=user_id, variant=variant)
    return DownloadUrl(url=url, expires_in=settings.s3_presign_ttl_seconds)

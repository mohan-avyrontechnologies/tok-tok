"""Users module — profiles, avatars, preferred language.

``/users/me`` returns more than ``/users/{id}`` on purpose: your own email
and the name variants the voice resolver uses are yours to see, and nobody
else's.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status

from toktok.api.deps import CurrentUserId, DbSession, SettingsDep
from toktok.modules.users.schemas import (
    AvatarUploadRequest,
    AvatarUploadTicket,
    ConfirmAvatarRequest,
    OwnProfile,
    PublicProfile,
    UpdateProfileRequest,
)
from toktok.modules.users.service import UserService
from toktok.providers.interfaces import StorageProvider
from toktok.providers.registry import get_storage_provider

router = APIRouter(prefix="/users", tags=["users"])

StorageDep = Annotated[StorageProvider, Depends(get_storage_provider)]


def _service(db: DbSession, settings: SettingsDep, storage: StorageDep) -> UserService:
    return UserService(db, settings, storage)


ServiceDep = Annotated[UserService, Depends(_service)]


@router.get("/me", response_model=OwnProfile, summary="Your own profile")
async def get_me(service: ServiceDep, user_id: CurrentUserId) -> OwnProfile:
    return await service.get_own(user_id)


@router.patch("/me", response_model=OwnProfile, summary="Edit your profile")
async def update_me(
    body: UpdateProfileRequest, service: ServiceDep, user_id: CurrentUserId
) -> OwnProfile:
    return await service.update_own(user_id, body)


@router.post(
    "/me/avatar",
    response_model=AvatarUploadTicket,
    status_code=status.HTTP_201_CREATED,
    summary="Get a ticket to upload an avatar straight to storage",
)
async def create_avatar_upload(
    body: AvatarUploadRequest, service: ServiceDep, user_id: CurrentUserId
) -> AvatarUploadTicket:
    return await service.create_avatar_upload(
        user_id, mime_type=body.mime_type, size_bytes=body.size_bytes
    )


@router.put("/me/avatar", response_model=OwnProfile, summary="Confirm an uploaded avatar")
async def confirm_avatar(
    body: ConfirmAvatarRequest, service: ServiceDep, user_id: CurrentUserId
) -> OwnProfile:
    return await service.confirm_avatar(user_id, body.storage_key)


@router.get("/{user_id}", response_model=PublicProfile, summary="Another person's profile")
async def get_user(
    user_id: str,
    service: ServiceDep,
    _: CurrentUserId,
) -> PublicProfile:
    return await service.get_public(user_id)

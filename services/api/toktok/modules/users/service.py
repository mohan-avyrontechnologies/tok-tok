"""Profiles and avatars."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from toktok.config import Settings
from toktok.core import reminders as reminder_rules
from toktok.core.errors import NotFoundError, PermissionDeniedError, ValidationError
from toktok.core.ids import new_id
from toktok.db.models import Profile, User
from toktok.logging import get_logger
from toktok.modules.users.schemas import (
    AvatarUploadTicket,
    OwnProfile,
    PublicProfile,
    UpdateProfileRequest,
)
from toktok.providers.interfaces import StorageProvider

log = get_logger(__name__)

_EXTENSION_BY_MIME = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}

AVATAR_PREFIX = "avatars"


class UserService:
    def __init__(self, db: AsyncSession, settings: Settings, storage: StorageProvider) -> None:
        self.db = db
        self.settings = settings
        self.storage = storage

    async def get_own(self, user_id: str) -> OwnProfile:
        user = await self._load(user_id)
        profile = self._require_profile(user)
        return OwnProfile(
            id=user.id,
            display_name=profile.display_name,
            avatar_url=profile.avatar_url,
            status_text=profile.status_text,
            preferred_language=user.preferred_language,
            email=user.email,
            phone=user.phone,
            name_variants=list(profile.name_variants),
            platform_role=user.platform_role,
            timezone=user.timezone,
        )

    async def get_public(self, user_id: str) -> PublicProfile:
        user = await self._load(user_id)
        if not user.is_active:
            raise NotFoundError("That account no longer exists.")
        profile = self._require_profile(user)
        return PublicProfile(
            id=user.id,
            display_name=profile.display_name,
            avatar_url=profile.avatar_url,
            status_text=profile.status_text,
            preferred_language=user.preferred_language,
        )

    async def update_own(self, user_id: str, changes: UpdateProfileRequest) -> OwnProfile:
        user = await self._load(user_id)
        profile = self._require_profile(user)

        if changes.display_name is not None:
            previous = profile.display_name
            profile.display_name = changes.display_name
            # Keep the display name present in the variants the resolver
            # searches, without discarding variants the user added by hand.
            variants = [v for v in profile.name_variants if v != previous]
            if changes.display_name not in variants:
                variants.insert(0, changes.display_name)
            profile.name_variants = variants

        if changes.status_text is not None:
            profile.status_text = changes.status_text or None

        if changes.name_variants is not None:
            variants = list(changes.name_variants)
            if profile.display_name not in variants:
                variants.insert(0, profile.display_name)
            profile.name_variants = variants

        if changes.preferred_language is not None:
            if changes.preferred_language not in self.settings.supported_languages:
                supported = ", ".join(self.settings.supported_languages)
                raise ValidationError(f"Language not supported yet. Available: {supported}.")
            user.preferred_language = changes.preferred_language

        if changes.timezone is not None:
            # Validated by round-tripping it through the same resolver the
            # reminder rules use. A zone this machine cannot load would
            # silently fall back at parse time and set reminders an unknown
            # number of hours out, so it is rejected here where the user can
            # still see why.
            if reminder_rules.resolve_zone(changes.timezone).key != changes.timezone:
                raise ValidationError(f"{changes.timezone} is not a timezone we recognise.")
            user.timezone = changes.timezone

        await self.db.flush()
        log.info("users.profile_updated", user_id=user_id)
        return await self.get_own(user_id)

    async def create_avatar_upload(
        self, user_id: str, *, mime_type: str, size_bytes: int
    ) -> AvatarUploadTicket:
        extension = _EXTENSION_BY_MIME[mime_type]
        # A fresh key per upload rather than overwriting: a cached old avatar
        # never shadows the new one, and nothing is lost if the upload fails
        # halfway.
        storage_key = f"{AVATAR_PREFIX}/{user_id}/{new_id()}.{extension}"

        presigned = await self.storage.presign_upload(
            storage_key=storage_key, mime_type=mime_type, max_bytes=size_bytes
        )
        return AvatarUploadTicket(
            upload_url=presigned.url,
            fields=presigned.fields,
            storage_key=presigned.storage_key,
            expires_in=presigned.expires_in,
        )

    async def confirm_avatar(self, user_id: str, storage_key: str) -> OwnProfile:
        # The client tells us which key it uploaded, so the key must be one we
        # would have issued to this user. Without this check a caller could
        # point their avatar at any object in the bucket.
        expected_prefix = f"{AVATAR_PREFIX}/{user_id}/"
        if not storage_key.startswith(expected_prefix) or ".." in storage_key:
            raise PermissionDeniedError("That upload does not belong to this account.")

        user = await self._load(user_id)
        profile = self._require_profile(user)
        profile.avatar_url = self._public_url(storage_key)
        await self.db.flush()

        log.info("users.avatar_updated", user_id=user_id)
        return await self.get_own(user_id)

    # -- internals --------------------------------------------------------
    def _public_url(self, storage_key: str) -> str:
        base = (self.settings.s3_public_url or "").rstrip("/")
        return f"{base}/{self.settings.s3_bucket}/{storage_key}"

    async def _load(self, user_id: str) -> User:
        user = await self.db.scalar(
            select(User).options(selectinload(User.profile)).where(User.id == user_id)
        )
        if user is None:
            raise NotFoundError("That account no longer exists.")
        return user

    @staticmethod
    def _require_profile(user: User) -> Profile:
        if user.profile is None:  # pragma: no cover - registration always creates one
            raise NotFoundError("That profile is missing.")
        return user.profile

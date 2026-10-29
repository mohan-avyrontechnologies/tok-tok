"""Profiles and avatars."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from toktok.config import Settings
from toktok.core import person_names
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
            first_name=profile.first_name,
            last_name=profile.last_name,
            names_confirmed_at=profile.names_confirmed_at,
            name_variants=list(profile.name_variants),
            platform_role=user.platform_role,
            timezone=user.timezone,
            obligations_ui=self.settings.obligations_ui_enabled(user.id),
            quiet_hours_enabled=user.quiet_hours_enabled,
            quiet_start_hour=user.quiet_start_hour,
            quiet_end_hour=user.quiet_end_hour,
            notify_push=user.notify_push,
            announce_enabled=user.announce_enabled,
            announce_categories=user.announce_categories,
            notify_obligations=user.notify_obligations,
            open_task_reminders=user.open_task_reminders,
            reply_wait=user.reply_wait,
            default_recording_language=user.default_recording_language,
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

    @staticmethod
    def _rename(
        profile: Profile, *, first: str, last: str | None, shown: str | None = None
    ) -> None:
        """Set both halves, and everything derived from them.

        One place, because three things have to move together and two of them
        are easy to forget. `display_name` is derived — never assigned from a
        request — so the label and the halves cannot disagree. And both
        surfaces stay in `name_variants`, which is what the resolver actually
        searches: a renamed person whose variants still hold the old name
        would keep matching it, and one whose full name was never added could
        not be told apart from their namesake at all.

        Variants the person added by hand are kept. They are the ways their
        name is really said, and a surname correction is no reason to lose
        them.
        """
        was = [profile.display_name, profile.full_name]
        profile.first_name = first
        profile.last_name = last
        # `shown` only where the halves came out of a split; see the callers.
        profile.display_name = shown or person_names.display_from(first, last)

        kept = [v for v in profile.name_variants if v not in was]
        surfaces = [profile.full_name, profile.display_name]
        for surface in surfaces:
            if surface and surface not in kept:
                kept.insert(0, surface)
        profile.name_variants = kept[:10]

    async def update_own(self, user_id: str, changes: UpdateProfileRequest) -> OwnProfile:
        user = await self._load(user_id)
        profile = self._require_profile(user)

        # The two halves, however they arrived.
        #
        # `first_name` is the real field; `display_name` is still accepted
        # and split, so a client one version behind can rename somebody
        # rather than 422. One splitting rule, in `person_names`, shared with
        # registration and with the migration.
        #
        # `fields_set` rather than `is not None`, because clearing a last
        # name is a thing somebody needs to be able to do — a person with one
        # name, or a migration that cut a nickname in half and called the
        # second word a surname.
        sent = changes.model_fields_set
        if changes.first_name is not None or changes.display_name is not None:
            if changes.first_name is not None:
                first = changes.first_name
                last = changes.last_name if "last_name" in sent else profile.last_name
                self._rename(profile, first=first, last=last)
            else:
                # Split, which is a guess — so the name they asked to be
                # called stands, and only the halves behind it change. Same
                # rule as registration and as the migration: a cut at a space
                # nobody has confirmed does not get to rename anybody.
                first, last = person_names.split_one_name(changes.display_name)
                self._rename(profile, first=first, last=last, shown=changes.display_name)
            # Only when the person themselves sent both halves. Splitting a
            # `display_name` is another guess, and stamping it as confirmed
            # would retire the prompt on the strength of the same guess the
            # prompt exists to check.
            if changes.first_name is not None and "last_name" in sent:
                profile.names_confirmed_at = dt.datetime.now(dt.UTC)

        if changes.status_text is not None:
            profile.status_text = changes.status_text or None

        if changes.name_variants is not None:
            variants = list(changes.name_variants)
            # Both surfaces survive an explicit variant list. The display
            # name always did; the full name has to as well, because it is
            # the one that tells two people with the same first name apart,
            # and a variant list that dropped it would quietly undo that.
            for surface in (profile.full_name, profile.display_name):
                if surface and surface not in variants:
                    variants.insert(0, surface)
            profile.name_variants = variants[:10]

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

        # --- preferences ---
        if changes.quiet_hours_enabled is not None:
            user.quiet_hours_enabled = changes.quiet_hours_enabled

        # Checked against what the other hour will *be*, not what it was. The
        # schema can only compare two values that arrived together; a PATCH
        # that moves one hour onto the stored value of the other is a zero
        # length window too, and this is the only place that can see it.
        start = changes.quiet_start_hour if changes.quiet_start_hour is not None else None
        end = changes.quiet_end_hour if changes.quiet_end_hour is not None else None
        if start is not None or end is not None:
            resolved_start = start if start is not None else user.quiet_start_hour
            resolved_end = end if end is not None else user.quiet_end_hour
            if resolved_start == resolved_end:
                raise ValidationError(
                    "Quiet hours cannot start and end at the same hour. "
                    "Turn them off instead if that is what you meant."
                )
            user.quiet_start_hour = resolved_start
            user.quiet_end_hour = resolved_end

        if changes.notify_push is not None:
            user.notify_push = changes.notify_push
        if changes.announce_enabled is not None:
            user.announce_enabled = changes.announce_enabled
        if changes.announce_categories is not None:
            # An empty list is a real answer here — somebody who turned every
            # category off — so it is stored as `[]` rather than folded back
            # to NULL. NULL means "has not chosen", which the server reads as
            # all of them, and collapsing the two would turn "silence me"
            # into "announce everything".
            user.announce_categories = changes.announce_categories

        if changes.notify_obligations is not None:
            user.notify_obligations = changes.notify_obligations

        if changes.reply_wait is not None:
            # The asker's patience. Stored as given: the schema's `Literal`
            # refused anything else and the table has the same four as a
            # check constraint.
            user.reply_wait = changes.reply_wait

        if changes.open_task_reminders is not None:
            # Stored as given. The schema's `Literal` already refused
            # anything else, and the table has the same four values as a
            # check constraint — so a value reaching here is one of them, and
            # a bug that got past both should fail on flush rather than be
            # quietly rewritten.
            user.open_task_reminders = changes.open_task_reminders

        if changes.default_recording_language is not None:
            # Empty string clears it, which is how a client says "go back to
            # following my interface language" — see the schema.
            wanted = changes.default_recording_language.strip()
            if not wanted:
                user.default_recording_language = None
            elif wanted not in self.settings.supported_languages:
                supported = ", ".join(self.settings.supported_languages)
                raise ValidationError(f"Language not supported yet. Available: {supported}.")
            else:
                user.default_recording_language = wanted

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
        """An unsigned URL into the media bucket — which is now private.

        So this returns a link that will not load, and it is left here rather
        than quietly changed because the fix is not a one-liner and pretending
        otherwise would be worse.

        The bucket was `public_read` and every object in it was fetchable by
        anyone with the key. That is fixed: media lives in a private bucket
        and is served by `providers/s3.py`'s presigned downloads, which expire
        in fifteen minutes.

        Avatars cannot use the same trick as they stand, because this value is
        **persisted** in `profiles.avatar_url` and a presigned URL expires. It
        needs the key stored instead and the signing done on read — and
        `avatar_url` is returned by the admin, auth and users surfaces, so
        that is several read paths, not one.

        Nothing is broken today: no profile has an avatar, 0 of 21. The first
        one set would get a dead link, which is why this docstring exists.
        """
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

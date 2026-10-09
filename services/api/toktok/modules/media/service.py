"""Uploads and attachments.

The shape of an upload:

1. The client asks for a **ticket** — we check the type and size it claims,
   mint a storage key it does not get to choose, and hand back a presigned
   POST.
2. The client uploads **straight to storage**. The bytes never pass through
   the API, which matters far more on a phone network than on a desk.
3. The client sends a message naming the key. The server then **asks storage
   what is actually there** and validates that, because a client that claimed
   a 2 KB PNG in step 1 can still have uploaded a 40 MB executable in step 2.

Step 3 is the one that must not be skipped. Everything in step 1 is a claim.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.config import Settings
from toktok.core.errors import NotFoundError, PermissionDeniedError, ValidationError
from toktok.core.ids import new_id
from toktok.db.models import Attachment, Message
from toktok.jobs import GENERATE_THUMBNAIL, enqueue
from toktok.logging import get_logger
from toktok.modules.conversations.service import ConversationService
from toktok.modules.media.rules import (
    MAX_BYTES,
    AttachmentKind,
    extension_for,
    kind_for,
    safe_filename,
)
from toktok.modules.media.schemas import AttachmentOut, UploadTicket
from toktok.providers.interfaces import StorageProvider

log = get_logger(__name__)

MEDIA_PREFIX = "conversations"


class MediaService:
    def __init__(self, db: AsyncSession, settings: Settings, storage: StorageProvider) -> None:
        self.db = db
        self.settings = settings
        self.storage = storage
        self.conversations = ConversationService(db)

    # -- step 1: the ticket -----------------------------------------------
    async def create_ticket(
        self, *, conversation_id: str, user_id: str, mime_type: str, size_bytes: int
    ) -> UploadTicket:
        await self.conversations.require_member(conversation_id, user_id)

        normalised = mime_type.strip().lower()
        kind = kind_for(normalised)
        if kind is None:
            raise ValidationError("Tok-Tok cannot send that kind of file.")

        cap = MAX_BYTES[kind]
        if size_bytes <= 0 or size_bytes > cap:
            raise ValidationError(
                f"{kind.capitalize()} files are limited to {cap // (1024 * 1024)} MB."
            )

        # The server builds the key. The client never chooses where its bytes
        # land, so the ownership check on attach is structural rather than a
        # lookup that could be wrong.
        storage_key = (
            f"{MEDIA_PREFIX}/{conversation_id}/{user_id}/{new_id()}.{extension_for(normalised)}"
        )
        presigned = await self.storage.presign_upload(
            storage_key=storage_key, mime_type=normalised, max_bytes=size_bytes
        )
        return UploadTicket(
            upload_url=presigned.url,
            fields=presigned.fields,
            storage_key=presigned.storage_key,
            expires_in=presigned.expires_in,
            kind=kind,
        )

    # -- step 3: attaching -------------------------------------------------
    async def attach(
        self,
        *,
        message: Message,
        user_id: str,
        storage_key: str,
        original_filename: str | None,
    ) -> Attachment:
        """Verify an uploaded object and record it against a message."""
        expected_prefix = f"{MEDIA_PREFIX}/{message.conversation_id}/{user_id}/"
        if not storage_key.startswith(expected_prefix) or ".." in storage_key:
            # The key encodes who uploaded it and where, so anything outside
            # this caller's own prefix is somebody else's object.
            raise PermissionDeniedError("That upload does not belong to this conversation.")

        stored = await self.storage.head_object(storage_key=storage_key)
        if stored is None:
            raise ValidationError("That upload did not finish. Try sending it again.")

        # Everything from here uses what storage reports, not what the client
        # said.
        actual_type = stored.mime_type.split(";")[0].strip().lower()
        kind = kind_for(actual_type)
        if kind is None:
            await self.storage.delete_object(storage_key=storage_key)
            raise ValidationError("Tok-Tok cannot send that kind of file.")

        cap = MAX_BYTES[kind]
        if stored.size_bytes <= 0 or stored.size_bytes > cap:
            await self.storage.delete_object(storage_key=storage_key)
            raise ValidationError(
                f"{kind.capitalize()} files are limited to {cap // (1024 * 1024)} MB."
            )

        attachment = Attachment(
            id=new_id(),
            message_id=message.id,
            kind=kind,
            storage_key=storage_key,
            mime_type=actual_type,
            size_bytes=stored.size_bytes,
            original_filename=safe_filename(original_filename),
            meta={},
        )
        self.db.add(attachment)
        await self.db.flush()

        if kind == "image":
            # Out of band: resizing a 10 MB photo inside the request would
            # hold a worker for the length of the resize, and a picture that
            # arrives without a preview is still a picture.
            await enqueue(GENERATE_THUMBNAIL, attachment.id)

        log.info("media.attached", kind=kind, bytes=stored.size_bytes)
        return attachment

    # -- reading ----------------------------------------------------------
    async def download_url(
        self, *, attachment_id: str, user_id: str, variant: str = "original"
    ) -> str:
        attachment = await self.db.scalar(select(Attachment).where(Attachment.id == attachment_id))
        if attachment is None:
            raise NotFoundError("That file does not exist.")

        message = await self.db.scalar(select(Message).where(Message.id == attachment.message_id))
        if message is None:  # pragma: no cover - cascade keeps these together
            raise NotFoundError("That file does not exist.")

        # Authorisation is membership of the conversation the file was sent
        # to. A presigned URL is a bearer token for the object, so it must not
        # be handed to anyone who could not already see the message.
        await self.conversations.require_member(message.conversation_id, user_id)

        key = attachment.storage_key
        if variant == "thumbnail":
            # Fall back to the original if the worker has not finished, so a
            # freshly sent picture still renders instead of showing nothing.
            key = str((attachment.meta or {}).get("thumbnail_key") or key)

        return await self.storage.presign_download(storage_key=key)

    async def readable(self, *, attachment_id: str, user_id: str) -> tuple[Attachment, bytes]:
        """An attachment and its bytes, if this person may see it.

        The same authorisation as `download_url`, and for the same reason: a
        file sent to a conversation belongs to that conversation, so the
        question is membership rather than who uploaded it. Handing the bytes
        to somebody who could not already open the message would be the same
        disclosure as handing them a presigned URL.

        The bytes come back here rather than a URL because the caller is the
        server itself — an analysis reads the file in-process and sends it to a
        model. There is no point presigning a link for ourselves.

        Named for what it answers: whether this attachment is readable *by this
        person*. The tuple is the answer and the file together, so a caller
        cannot accidentally use one without having asked for the other.
        """
        attachment = await self.db.scalar(select(Attachment).where(Attachment.id == attachment_id))
        if attachment is None:
            raise NotFoundError("That file does not exist.")

        message = await self.db.scalar(select(Message).where(Message.id == attachment.message_id))
        if message is None:  # pragma: no cover - cascade keeps these together
            raise NotFoundError("That file does not exist.")

        await self.conversations.require_member(message.conversation_id, user_id)

        if message.deleted_at is not None:
            # The sender withdrew it. `MessageService.delete` purges the object,
            # so there would be nothing to read even if this allowed it — and
            # analysing a withdrawn message would undo the withdrawal.
            raise NotFoundError("That file does not exist.")

        try:
            data = await self.storage.get_object(storage_key=attachment.storage_key)
        except Exception as exc:
            # The row says the object is there and storage disagrees. Reported
            # as missing rather than as a server fault: from the caller's side
            # the file cannot be read, and which of the two is wrong is not
            # something they can act on.
            log.warning(
                "media.object_unreadable", attachment_id=attachment_id, error=type(exc).__name__
            )
            raise NotFoundError("That file could not be read.") from exc

        return attachment, data

    def describable_name(self, attachment: Attachment) -> str:
        """A filename for the reader, which dispatches on the suffix.

        `extract_text` and `is_image` both decide what a file *is* from its
        name, and an attachment may not have one — a voice note has none, and
        several pickers hand over a photo with no filename at all. Without this
        a perfectly ordinary JPEG would miss the vision route, reach
        `extract_text`, and be refused as an unreadable type.

        The stored mime type is authoritative here, not the original name:
        `MediaService` verified it against the object in storage when the
        message was sent, which is more than can be said for whatever the
        sending device called the file.
        """
        suffix = extension_for(attachment.mime_type)
        original = (attachment.original_filename or "").strip()
        if original.lower().endswith(f".{suffix}"):
            return original
        if original:
            # Keep the name somebody recognises, and correct the extension to
            # the type the bytes actually are.
            return f"{original}.{suffix}"
        return f"{attachment.kind}.{suffix}"

    async def to_out(self, attachment: Attachment) -> AttachmentOut:
        return AttachmentOut(
            id=attachment.id,
            kind=attachment.kind,
            mime_type=attachment.mime_type,
            size_bytes=attachment.size_bytes,
            original_filename=attachment.original_filename,
            meta=attachment.meta or {},
        )

    @staticmethod
    def message_type_for(kind: AttachmentKind) -> str:
        return {"image": "image", "audio": "voice", "document": "file"}[kind]

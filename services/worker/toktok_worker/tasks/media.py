"""Image processing.

The first pipeline that does real work. It runs out of band because resizing
a 10 MB photo would otherwise hold an API worker for the length of the resize,
and because a failure here must not fail the send — a picture that arrives
without a thumbnail is still a picture.

Dimensions matter as much as the thumbnail: knowing them up front lets the
client reserve the right space in the thread, so a loading image does not
shove the conversation around as it appears.
"""

from __future__ import annotations

import io
from typing import Any

from PIL import Image, ImageOps
from sqlalchemy import select

from toktok.db.models import Attachment
from toktok.db.session import session_scope
from toktok.logging import get_logger
from toktok.providers.registry import get_storage_provider

log = get_logger(__name__)

# Wide enough to look sharp on a dense display at the size a thread shows it.
THUMBNAIL_MAX = (640, 640)
THUMBNAIL_QUALITY = 78

# Pillow refuses images above this many pixels by default; keeping the guard
# explicit means a decompression bomb is rejected rather than eating the
# worker's memory.
Image.MAX_IMAGE_PIXELS = 64_000_000


async def generate_thumbnail(ctx: dict[str, Any], attachment_id: str) -> dict[str, Any]:
    storage = get_storage_provider()

    async with session_scope() as db:
        attachment = await db.scalar(select(Attachment).where(Attachment.id == attachment_id))
        if attachment is None or attachment.kind != "image":
            return {"skipped": "not an image"}
        storage_key = attachment.storage_key

    raw = await storage.get_object(storage_key=storage_key)

    try:
        with Image.open(io.BytesIO(raw)) as image:
            width, height = image.size
            # exif_transpose first: a photo from a phone is usually stored
            # sideways with a rotation flag, and a thumbnail that ignores it
            # comes out on its side.
            corrected = ImageOps.exif_transpose(image) or image
            corrected = corrected.convert("RGB")
            corrected.thumbnail(THUMBNAIL_MAX, Image.Resampling.LANCZOS)

            buffer = io.BytesIO()
            corrected.save(buffer, format="JPEG", quality=THUMBNAIL_QUALITY, optimize=True)
            thumbnail = buffer.getvalue()
    except Exception as exc:
        # A corrupt or hostile image must not take the worker down, and the
        # message it belongs to has already been delivered.
        log.warning("media.thumbnail_failed", attachment_id=attachment_id, error=str(exc))
        async with session_scope() as db:
            attachment = await db.scalar(select(Attachment).where(Attachment.id == attachment_id))
            if attachment is not None:
                attachment.meta = {**(attachment.meta or {}), "thumbnail_failed": True}
        return {"failed": True}

    thumbnail_key = f"{storage_key.rsplit('.', 1)[0]}_thumb.jpg"
    await storage.put_object(storage_key=thumbnail_key, data=thumbnail, mime_type="image/jpeg")

    async with session_scope() as db:
        attachment = await db.scalar(select(Attachment).where(Attachment.id == attachment_id))
        if attachment is not None:
            # Only the key. Not a URL: the bucket is private, so a
            # bucket-relative link would serve an access-denied document
            # rather than a picture. Clients ask the API for a presigned
            # link, which keeps one authorisation path for every byte we
            # hand out.
            attachment.meta = {
                **(attachment.meta or {}),
                "width": width,
                "height": height,
                "thumbnail_key": thumbnail_key,
            }

    log.info(
        "media.thumbnail_ready",
        attachment_id=attachment_id,
        width=width,
        height=height,
        bytes=len(thumbnail),
    )
    return {"width": width, "height": height, "bytes": len(thumbnail)}

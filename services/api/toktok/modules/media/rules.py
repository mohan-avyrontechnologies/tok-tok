"""What Tok-Tok accepts, and how large.

An allowlist, never a blocklist. A blocklist is a promise to have thought of
every dangerous type in advance, which nobody can keep; an allowlist fails
closed on anything unfamiliar.

The caps are per kind because the reasons differ: an image is viewed inline so
it should stay small, a voice note is bounded by how long anyone will listen,
and a document is something people genuinely need to send at size.
"""

from __future__ import annotations

from typing import Literal

AttachmentKind = Literal["image", "audio", "document"]

IMAGE_TYPES = frozenset({"image/jpeg", "image/png", "image/webp", "image/gif"})

# Opus in WebM or Ogg is what browsers record; mp4/m4a is what phones record.
AUDIO_TYPES = frozenset(
    {"audio/webm", "audio/ogg", "audio/mpeg", "audio/mp4", "audio/wav", "audio/aac"}
)

DOCUMENT_TYPES = frozenset(
    {
        "application/pdf",
        "text/plain",
        "text/csv",
        "text/markdown",
        "application/msword",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/vnd.ms-excel",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.ms-powerpoint",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    }
)

ALLOWED_TYPES: dict[str, frozenset[str]] = {
    "image": IMAGE_TYPES,
    "audio": AUDIO_TYPES,
    "document": DOCUMENT_TYPES,
}

MAX_BYTES: dict[str, int] = {
    "image": 10 * 1024 * 1024,
    "audio": 25 * 1024 * 1024,
    "document": 50 * 1024 * 1024,
}

EXTENSIONS: dict[str, str] = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mpeg": "mp3",
    "audio/mp4": "m4a",
    "audio/wav": "wav",
    "audio/aac": "aac",
    "application/pdf": "pdf",
    "text/plain": "txt",
    "text/csv": "csv",
    "text/markdown": "md",
    "application/msword": "doc",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.ms-excel": "xls",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "application/vnd.ms-powerpoint": "ppt",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
}

MAX_VOICE_DURATION_MS = 10 * 60 * 1000
MAX_WAVEFORM_PEAKS = 512
MAX_FILENAME_LENGTH = 255


def kind_for(mime_type: str) -> AttachmentKind | None:
    """Which bucket a type belongs to, or None if we do not accept it."""
    for kind, allowed in ALLOWED_TYPES.items():
        if mime_type in allowed:
            return kind  # type: ignore[return-value]
    return None


def extension_for(mime_type: str) -> str:
    return EXTENSIONS.get(mime_type, "bin")


def safe_filename(name: str | None) -> str | None:
    """Strip anything that could escape a directory or confuse a download.

    The name is only ever shown and used as a download filename — it never
    touches the storage key, which the server builds itself. This is belt and
    braces for the display path.
    """
    if not name:
        return None
    cleaned = name.replace("\\", "/").split("/")[-1].strip()
    cleaned = "".join(ch for ch in cleaned if ch.isprintable() and ch not in '\r\n\t"')
    cleaned = cleaned.lstrip(".")
    return cleaned[:MAX_FILENAME_LENGTH] or None

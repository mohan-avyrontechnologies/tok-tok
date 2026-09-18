"""Media shapes."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from toktok.modules.media.rules import MAX_BYTES, kind_for

AttachmentKind = Literal["image", "audio", "document"]


class UploadTicketRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mime_type: str
    size_bytes: Annotated[int, Field(gt=0, le=max(MAX_BYTES.values()))]

    @field_validator("mime_type")
    @classmethod
    def check_type(cls, value: str) -> str:
        normalised = value.split(";")[0].strip().lower()
        if kind_for(normalised) is None:
            raise ValueError("Tok-Tok cannot send that kind of file.")
        return normalised


class UploadTicket(BaseModel):
    """Everything the client needs to POST the file straight to storage."""

    upload_url: str
    fields: dict[str, str]
    storage_key: str
    expires_in: int
    kind: AttachmentKind


class AttachmentOut(BaseModel):
    id: str
    kind: AttachmentKind
    mime_type: str
    size_bytes: int
    original_filename: str | None
    # Width, height and the thumbnail key for images once the worker has run.
    meta: dict[str, Any] = Field(default_factory=dict)


class DownloadUrl(BaseModel):
    url: str
    expires_in: int

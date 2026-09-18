"""Message shapes."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

MessageType = Literal["text", "voice", "image", "file", "system"]


class MessageOut(BaseModel):
    id: str
    conversation_id: str
    sender_id: str | None
    seq: int
    type: MessageType
    body: str | None
    reply_to_id: str | None
    created_at: dt.datetime
    edited_at: dt.datetime | None
    deleted_at: dt.datetime | None
    # Populated for type='system': the structured event, so the client can
    # render it in the reader's own language rather than showing a sentence
    # the server baked in English.
    meta: dict[str, Any] = Field(default_factory=dict)


class SendMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The client mints this before sending and reuses it on retry, which is
    # what makes send idempotent over a flaky connection. Omit it and the
    # server assigns one, but then a retry creates a duplicate.
    id: str | None = None
    body: Annotated[str, Field(max_length=8000)] | None = None
    type: Literal["text"] = "text"
    reply_to_id: str | None = None


class EditMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: Annotated[str, Field(min_length=1, max_length=8000)]


class MessagePage(BaseModel):
    messages: list[MessageOut]
    has_more: bool
    # Lets a client tell at a glance whether it is caught up, without
    # comparing against its own last-seen value from another response.
    conversation_last_seq: int

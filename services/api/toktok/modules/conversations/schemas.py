"""Conversation shapes."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict


class ConversationMemberSummary(BaseModel):
    user_id: str
    display_name: str
    avatar_url: str | None
    role: Literal["owner", "admin", "member"]
    # How far this member has read. Everyone in the conversation can see it —
    # that is what a read receipt is.
    last_read_seq: int


class MessagePreview(BaseModel):
    id: str
    seq: int
    sender_id: str | None
    type: str
    body: str | None
    created_at: dt.datetime
    deleted_at: dt.datetime | None


class ConversationSummary(BaseModel):
    id: str
    type: Literal["direct", "group"]
    title: str | None
    avatar_url: str | None
    last_seq: int
    last_message_at: dt.datetime | None
    last_message: MessagePreview | None
    members: list[ConversationMemberSummary]
    # Derived per-viewer, not stored: last_seq minus your own read watermark.
    unread_count: int
    muted_until: dt.datetime | None
    archived: bool


class OpenDirectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str


class ConversationListResponse(BaseModel):
    conversations: list[ConversationSummary]

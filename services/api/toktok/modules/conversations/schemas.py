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


class AssistSetting(BaseModel):
    """Turning the reading on or off for one conversation.

    `enabled: null` is not "off" — it puts the conversation back on the
    default for its kind, which is on for a direct chat and off for a
    group. Somebody who turns it off and later changes their mind should
    be able to get back to "whatever the product decides" rather than being
    stuck with a choice they made once.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool | None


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
    # Whether Tok-Tok reads this conversation for commitments — questions
    # somebody is waiting on, promises with a deadline.
    #
    # Resolved, not raw: the column is three-valued, where NULL means "the
    # default for this kind". A client showing a switch needs to know what
    # is actually happening, and "null" is not an answer to that.
    assist_enabled: bool


class OpenDirectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str


class ConversationListResponse(BaseModel):
    conversations: list[ConversationSummary]

"""System messages.

A system message records something that happened to the conversation itself —
someone joined, someone was removed, the name changed. It occupies a sequence
number like any other message, so it appears in the timeline where it belongs
and every client receives it through the ordinary delivery path.

The payload is **structured, never rendered prose**. Storing "Abhilash added
Uday" would make it impossible to show that sentence in Telugu to a Telugu
reader, which is the whole point of this product. The client turns the event
into words in the reader's own language.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any


class SystemEvent(StrEnum):
    GROUP_CREATED = "group_created"
    MEMBERS_ADDED = "members_added"
    MEMBER_REMOVED = "member_removed"
    MEMBER_LEFT = "member_left"
    MEMBER_JOINED_VIA_INVITE = "member_joined_via_invite"
    ROLE_CHANGED = "role_changed"
    OWNERSHIP_TRANSFERRED = "ownership_transferred"
    TITLE_CHANGED = "title_changed"


def payload(
    event: SystemEvent,
    *,
    actor_id: str | None = None,
    target_ids: list[str] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Build the JSON stored on ``messages.meta``.

    ``actor_id`` may be absent when the system acted on its own — for example
    ownership passing automatically because the owner left.
    """
    body: dict[str, Any] = {"event": event.value}
    if actor_id is not None:
        body["actor_id"] = actor_id
    if target_ids:
        body["target_ids"] = target_ids
    body.update(extra)
    return body

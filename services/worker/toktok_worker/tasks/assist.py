"""Reading a message, off the path that delivers it.

A separate job from `push_message` on purpose. Push is what somebody is
waiting on — the notification that a message arrived — and extraction is a
model call that may take seconds. Sharing a job would mean every message in
every watched conversation delivered as slowly as the slowest reading.

So sending a message never gets slower, however heavy this becomes.

Failure here is quiet by design. A commitment that was not spotted is a
reminder nobody knew to expect; a job that retried forever because one
message upset a model would be a queue that stops delivering everything
else. Nothing this task does is load-bearing for chat.
"""

from __future__ import annotations

from typing import Any

from toktok.config import get_settings
from toktok.db.models import Message
from toktok.db.session import session_scope
from toktok.logging import get_logger
from toktok.modules.assist.service import AssistService
from toktok.modules.reminders.service import ReminderService
from toktok.providers.registry import get_llm_provider

log = get_logger(__name__)


async def read_for_commitments(ctx: dict[str, Any], message_id: str) -> dict[str, Any]:
    """Close anything the sender owed, then read what they just said.

    Closing comes first, and it is free. A person who answers a question is
    usually also saying something new, and the watch they just settled must
    not survive into the reading of their own reply.
    """
    settings = get_settings()

    async with session_scope() as db:
        message = await db.get(Message, message_id)
        if message is None or message.sender_id is None:
            return {"read": False, "reason": "gone"}

        service = AssistService(
            db,
            get_llm_provider(),
            ReminderService(db, settings, get_llm_provider()),
        )

        closed = await service.close_watches(
            conversation_id=message.conversation_id, sender_id=message.sender_id
        )

        try:
            intent = await service.read_message(message_id)
        except Exception as exc:
            # Swallowed deliberately — see the module docstring. Logged with
            # the failure class and never the message body, which is
            # somebody's conversation.
            log.warning("assist.read_failed", message_id=message_id, error=type(exc).__name__)
            return {"read": False, "closed": closed, "error": type(exc).__name__}

        if intent is None:
            return {"read": False, "closed": closed, "reason": "not a candidate"}
        return {"read": True, "closed": closed, "kind": intent.kind}

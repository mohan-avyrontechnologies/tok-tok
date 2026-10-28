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
from toktok.modules.obligations.engine import ObligationEngine
from toktok.modules.reminders.service import ReminderService
from toktok.providers.registry import get_llm_provider
from toktok_worker.tasks.obligations import (
    _noted_line,
    announce_added,
    announce_money,
    announce_obligation_done,
)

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

        failure: str | None = None
        intent = None
        try:
            intent = await service.read_message(message_id)
        except Exception as exc:
            # Swallowed deliberately — see the module docstring. Logged with
            # the failure class and never the message body, which is
            # somebody's conversation.
            failure = type(exc).__name__
            log.warning("assist.read_failed", message_id=message_id, error=failure)

        # The new engine reads the same message and writes obligations.
        # Deliberately after the old path and in its own try — the reminders
        # people are already relying on must not start failing because the
        # engine being compared against them has a bad day.
        #
        # It used to notify nobody, which was the right way to start a second
        # engine running beside a live one and the wrong way to leave it: the
        # first a person heard of a task it had created was the reminder
        # firing. `announce_added` below is that half, and it runs outside
        # this session for the reason the sweep's delivery does.
        obligations: list[str] = []
        added: list[str] = []
        noted: list[tuple[str, str]] = []
        # Declared out here with the others, because the reading below is
        # wrapped in a `try` that swallows: a failure part-way through must
        # leave these empty rather than unbound.
        finished: list[str] = []
        sender_id: str | None = None
        try:
            engine = ObligationEngine(db, get_llm_provider())
            # Settled first, before anything is read out of this message.
            #
            # Free — one indexed UPDATE — and the order matters: a reply that
            # both answers an old question and makes a new promise should
            # close the one and open the other, and the other way round would
            # let the new row be mistaken for the old one.
            #
            # Any message from the person who was asked counts. See
            # `answered_by` for why judging the reply is not worth a model
            # call on every message in every chat.
            said = await db.get(Message, message_id)
            sender_id = said.sender_id if said is not None else None
            if said is not None:
                await engine.answered_by(said)
            rows = await engine.read_message(message_id)
            # All read inside the session: these instances are detached once
            # it closes.
            obligations = [row.state for row in rows]
            added = [row.id for row in rows]
            # Anything this message finished, so the person waiting for it
            # hears so.
            #
            # The same notification the Done button produces, from the other
            # way of saying it: "done, sent it" in a chat moves the row
            # exactly as a tap does, and a person who said it out loud should
            # not have to also tap something for the other side to find out.
            #
            # Only rows the sender owns. A message cannot finish somebody
            # else's work, and `done_nudge` checks it again — this is the
            # cheap half of the same rule, and it keeps the queue from
            # carrying jobs that will decide to do nothing.
            finished = [
                row.id
                for row in rows
                if row.state == "completed" and sender_id and row.owner_id == sender_id
            ]
            # And any debt the same message stated. A message can produce an
            # obligation, a ledger entry, both or neither — see
            # `_read_message_money`.
            noted = [(entry.owner_id, _noted_line(entry)) for entry in engine.noted_money]
        except Exception as exc:
            log.warning("obligation.read_failed", message_id=message_id, error=type(exc).__name__)

        if failure is not None:
            result: dict[str, Any] = {
                "read": False,
                "closed": closed,
                "error": failure,
                "obligations": obligations,
            }
        elif intent is None:
            result = {
                "read": False,
                "closed": closed,
                "reason": "not a candidate",
                "obligations": obligations,
            }
        else:
            result = {
                "read": True,
                "closed": closed,
                "kind": intent.kind,
                "obligations": obligations,
            }

    # Outside the session on purpose, and outside every early return — which
    # is why the three results above became one variable. A task was created
    # whether or not the old assist path read the message successfully, and
    # the person has to be told either way: a silent creation is the thing
    # this exists to stop, and "we were busy failing at something else" is
    # not a reason it would be acceptable.
    announced = await announce_added(ctx, added)
    # The notification *is* the confirmation for a money entry — "Noted: Hari
    # owes you ₹2,000 · tap to undo" — so this is not optional decoration on
    # top of the row. Without it the chat path would be exactly the silent
    # creation the ledger was designed to avoid.
    told = await announce_money(ctx, noted)
    # And whoever was waiting for anything this message finished. Outside the
    # session for the reason the two above are: the rows are committed and the
    # locks released before any network call.
    for obligation_id in finished:
        await announce_obligation_done(ctx, obligation_id, sender_id or "")
    return {**result, **announced, "noted": told, "finished": len(finished)}

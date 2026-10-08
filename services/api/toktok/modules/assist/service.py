"""Reading chat for things somebody will need reminding of.

The shape, end to end:

    a message arrives
        -> close anything this person was owed          (free, SQL)
        -> is assist on for this conversation?          (free)
        -> has this message been read already?          (free, unique index)
        -> does it look like a commitment?              (free, regex)
        -> ask the model                                (one call, rarely)
        -> confident enough?                            (free)
        -> write a watch, or a pair of reminders

Every step before the model call is free, and each one throws away most of
what reaches it. That ordering is the feature: the model is the last resort,
not the first.

Two rules this module exists to keep.

**Nothing is read twice.** `message_intents` has a unique index on the
message, so a retried job, a replayed queue or a second worker cannot pay
for the same call again or turn one sentence into two promises.

**Nothing happens invisibly.** Every intent is recorded, including the ones
that found nothing and the ones the model was unsure about. When somebody
asks why their promise was not picked up, the answer exists.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.core.commitments import triage
from toktok.core.ids import new_id
from toktok.db.models import (
    Conversation,
    ConversationMember,
    Message,
    MessageIntent,
    Profile,
    Reminder,
    ReplyWatch,
    User,
)
from toktok.logging import get_logger
from toktok.modules.assist.schemas import COMMITMENT_SCHEMA, MIN_CONFIDENCE, system_prompt
from toktok.modules.reminders.service import ReminderService
from toktok.providers.interfaces import LlmProvider

log = get_logger(__name__)

# How long somebody gets to answer before they are nudged about it. Long
# enough that a normal conversation closes the watch on its own — most
# questions are answered within minutes and should never produce a reminder
# at all.
REPLY_NUDGE = dt.timedelta(hours=3)

# The promiser is nudged before the deadline, so there is still time to do
# the thing. A reminder that arrives at the moment something was due is a
# reproach rather than a reminder.
PROMISE_LEAD = dt.timedelta(hours=1)

# The person waiting is nudged after it, so they are chasing something that
# is actually late rather than something that still has ten minutes.
FOLLOW_UP_DELAY = dt.timedelta(minutes=30)

# Below this, a promise deadline is too close to split into a before and an
# after. One reminder at the deadline is more useful than two a minute apart.
MIN_SPLIT = dt.timedelta(minutes=20)


def assist_is_on(conversation: Conversation) -> bool:
    """Whether this conversation is read at all.

    NULL means "the default for this kind": on for a direct chat, off for a
    group. A group is where a casual aside becomes a tracked commitment in
    front of other people, and that is asked for rather than assumed.
    """
    if conversation.assist_enabled is not None:
        return conversation.assist_enabled
    return conversation.type == "direct"


class AssistService:
    def __init__(self, db: AsyncSession, llm: LlmProvider, reminders: ReminderService) -> None:
        self.db = db
        self.llm = llm
        self.reminders = reminders

    @property
    def schedules_its_own_reminders(self) -> bool:
        """Whether this path still *delivers*, or only records.

        Keyed on `obligations_notify` rather than on a switch of its own, and
        that is the point: one setting, two paths, and no arrangement in which
        both are nudging or neither is. Two systems confidently reminding the
        same person about the same promise is worse than either alone; nobody
        being reminded at all is worse than both.

        When the obligation engine is delivering, this path keeps reading
        messages and keeps writing `message_intents` — that is the audit trail
        and the mark the thread shows beside a message — and stops creating
        reply watches and reminders. The reading was never the duplicated part.
        """
        return not self.reminders.settings.obligations_notify

    # -- closing what a reply settles -------------------------------------
    async def close_watches(self, *, conversation_id: str, sender_id: str) -> int:
        """Anything this person owed in this conversation is now answered.

        *Any* message closes it, deliberately. Judging whether a particular
        reply actually answered the question would mean a model call on
        every message in every watched chat, and would still be wrong
        sometimes. This is wrong in the cheap direction: the cost is a nudge
        that never happens, against the cost of chasing somebody about a
        thing they already dealt with — which is how an app gets muted.
        """
        open_watches = list(
            await self.db.scalars(
                select(ReplyWatch).where(
                    ReplyWatch.conversation_id == conversation_id,
                    ReplyWatch.awaited_id == sender_id,
                    ReplyWatch.status == "open",
                )
            )
        )
        if not open_watches:
            return 0

        now = dt.datetime.now(dt.UTC)
        reminder_ids = [w.reminder_id for w in open_watches if w.reminder_id]
        for watch in open_watches:
            watch.status = "answered"
            watch.answered_at = now

        if reminder_ids:
            # Cancelled rather than completed: nobody did the thing the
            # reminder described, the reason for it simply stopped existing.
            await self.db.execute(
                update(Reminder)
                .where(Reminder.id.in_(reminder_ids), Reminder.status == "pending")
                .values(status="cancelled")
            )

        log.info("assist.watches_closed", count=len(open_watches), user_id=sender_id)
        return len(open_watches)

    # -- reading ----------------------------------------------------------
    async def read_message(self, message_id: str) -> MessageIntent | None:
        """Look at one message and write whatever it commits somebody to.

        Returns the intent that was recorded, or None when the message was
        never a candidate — deleted, a system event, or in a conversation
        that is not read.
        """
        message = await self.db.get(Message, message_id)
        if message is None or message.deleted_at is not None:
            return None
        if message.type == "system" or message.sender_id is None:
            return None

        conversation = await self.db.get(Conversation, message.conversation_id)
        if conversation is None or not assist_is_on(conversation):
            return None

        # Already read. The unique index would catch a duplicate write, but
        # checking first avoids a pointless model call and an aborted
        # transaction.
        seen = await self.db.scalar(
            select(MessageIntent.id).where(MessageIntent.message_id == message_id)
        )
        if seen is not None:
            return None

        looks = triage(message.body)
        if not looks:
            return await self._record(message, kind="none", confidence=1.0, payload={})

        sender = await self.db.get(User, message.sender_id)
        zone = (sender.timezone if sender else None) or "Asia/Kolkata"
        result = await self.llm.extract(
            system=system_prompt(now=dt.datetime.now(dt.UTC).isoformat(), timezone=zone),
            prompt=message.body or "",
            schema=COMMITMENT_SCHEMA,
            max_tokens=400,
        )
        data = result.data
        kind = str(data.get("kind") or "none")
        confidence = float(data.get("confidence") or 0.0)

        if kind not in ("reply_required", "promise") or confidence < MIN_CONFIDENCE:
            # Recorded, not acted on. The record is what stops it being read
            # again, and what answers "why was nothing created" later.
            return await self._record(
                message,
                kind="none",
                confidence=confidence,
                payload={"model_said": kind, "summary": data.get("summary")},
                model=result.model,
            )

        # The model's kind has to survive the gate's opinion too. A model
        # calling something a promise when no time was ever mentioned is a
        # model inventing a deadline, which is the one thing it was told not
        # to do.
        if kind not in looks.kinds:
            log.info("assist.kind_rejected", said=kind, allowed=sorted(looks.kinds))
            return await self._record(
                message,
                kind="none",
                confidence=confidence,
                payload={"model_said": kind},
                model=result.model,
            )

        summary = str(data.get("summary") or "").strip()
        if kind == "reply_required":
            await self._watch_for_reply(message, conversation, summary)
        else:
            await self._track_promise(message, conversation, summary, data.get("due_at"), zone)

        return await self._record(
            message,
            kind=kind,
            confidence=confidence,
            payload={"summary": summary, "due_at": data.get("due_at")},
            model=result.model,
        )

    # -- what each kind does ----------------------------------------------
    async def _watch_for_reply(
        self, message: Message, conversation: Conversation, summary: str
    ) -> None:
        """Note that somebody is waiting, and nudge if they stay waiting."""
        if not self.schedules_its_own_reminders:
            # Retired. The obligation engine has read the same message and is
            # tracking the same question, with a state this path never had.
            return
        awaited_id = await self._other_member(conversation, message.sender_id)
        if awaited_id is None:
            # A group: the question was asked of the room, and guessing who
            # owes the answer would nudge the wrong person. Skipped rather
            # than approximated.
            return

        asker_name = await self._name_of(message.sender_id)

        reminder = await self.reminders.create(
            user_id=awaited_id,
            title=f"{asker_name} is waiting for your reply about {summary}",
            due_at=dt.datetime.now(dt.UTC) + REPLY_NUDGE,
            timezone=None,
            recurrence=None,
            reminder_type="reply_required",
            source_message_id=message.id,
            source="text",
        )
        self.db.add(
            ReplyWatch(
                id=new_id(),
                conversation_id=conversation.id,
                message_id=message.id,
                asker_id=message.sender_id or "",
                awaited_id=awaited_id,
                status="open",
                reminder_id=reminder.id,
            )
        )

    async def _track_promise(
        self,
        message: Message,
        conversation: Conversation,
        summary: str,
        raw_due: object,
        timezone: str,
    ) -> None:
        """Nudge whoever promised, then whoever is waiting.

        In that order, and that is the whole idea: the first reminder is a
        chance to keep the promise, and only the second is a reason to chase
        it. Reminding the person waiting first would make an assistant that
        is better at complaining than at helping.
        """
        if not self.schedules_its_own_reminders:
            # Retired, as above. The obligation engine's `promised` state and
            # its lead-time schedule replace the two reminders this created.
            return

        due_at = _as_instant(raw_due, timezone=timezone)
        if due_at is None:
            return

        now = dt.datetime.now(dt.UTC)
        if due_at <= now:
            # The model read a time that has already passed. Nothing useful
            # can be scheduled and the reading is still recorded by caller.
            log.info("assist.promise_in_the_past", message_id=message.id)
            return

        promiser_name = await self._name_of(message.sender_id)
        local = _spoken_time(due_at, timezone)

        # Far enough out to be worth a heads-up before the deadline.
        if due_at - now > MIN_SPLIT:
            await self.reminders.create(
                user_id=message.sender_id or "",
                title=f"You said you would finish {summary} by {local}",
                due_at=max(due_at - PROMISE_LEAD, now + dt.timedelta(minutes=1)),
                timezone=None,
                recurrence=None,
                reminder_type="promise",
                source_message_id=message.id,
                source="text",
            )

        waiting_id = await self._other_member(conversation, message.sender_id)
        if waiting_id is None:
            # A group. The promise is still tracked for whoever made it;
            # there is no single person to hand the follow-up to.
            return

        await self.reminders.create(
            user_id=waiting_id,
            title=f"{promiser_name} said {summary} would be done by {local}. Worth following up.",
            due_at=due_at + FOLLOW_UP_DELAY,
            timezone=None,
            recurrence=None,
            reminder_type="follow_up",
            source_message_id=message.id,
            source="text",
        )

    # -- helpers ----------------------------------------------------------
    async def _name_of(self, user_id: str | None) -> str:
        """What to call somebody inside a reminder they will read later.

        The display name lives on `profiles`, not `users` — a reminder that
        said "01M3F…  is waiting for your reply" would be unreadable, and
        falling back to "Someone" at least still makes a sentence.
        """
        if user_id is None:
            return "Someone"
        name = await self.db.scalar(select(Profile.display_name).where(Profile.user_id == user_id))
        return str(name) if name else "Someone"

    async def _other_member(self, conversation: Conversation, sender_id: str | None) -> str | None:
        """The one other person, or None when there is not exactly one."""
        if conversation.type != "direct":
            return None
        members = list(
            await self.db.scalars(
                select(ConversationMember.user_id).where(
                    ConversationMember.conversation_id == conversation.id
                )
            )
        )
        others = [m for m in members if m != sender_id]
        return others[0] if len(others) == 1 else None

    async def _record(
        self,
        message: Message,
        *,
        kind: str,
        confidence: float,
        payload: dict[str, object],
        model: str | None = None,
    ) -> MessageIntent:
        intent = MessageIntent(
            id=new_id(),
            message_id=message.id,
            conversation_id=message.conversation_id,
            kind=kind,
            confidence=confidence,
            payload=payload,
            model=model,
        )
        self.db.add(intent)
        await self.db.flush()
        return intent


def _as_instant(raw: object, *, timezone: str) -> dt.datetime | None:
    """The model's ISO string as a UTC instant, or None if it is not one."""
    from toktok.core import reminders as rules

    if not isinstance(raw, str) or not raw:
        return None
    try:
        parsed = dt.datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        # The model is asked for an offset and does not always give one.
        # Local is what it meant — reading 11 AM as UTC would move the
        # promise into the middle of somebody's night.
        parsed = parsed.replace(tzinfo=rules.resolve_zone(timezone))
    return parsed.astimezone(dt.UTC)


def _spoken_time(when: dt.datetime, timezone: str | None) -> str:
    """ "11:00 AM" — in the reader's zone, not UTC."""
    from toktok.core import reminders as rules

    local = when.astimezone(rules.resolve_zone(timezone))
    # `%-I` strips the leading zero on Linux and raises on Windows, where
    # this is developed. `lstrip` is the portable version of the same thing.
    return local.strftime("%I:%M %p").lstrip("0")

"""The engine. One of them, for every source.

A task found in a chat message and a task found in a meeting recording differ
in `source_kind` and in nothing else. They get the same row, the same state
machine, the same reminder policy and the same views — which is the point of
building this rather than bolting action items onto recordings and reply
watches onto messages and having two half-features that disagree.

## What this will not do

**It will not create an obligation for a name it cannot resolve.** A row
pointing at "Speaker 2" is worse than no row: nobody can be reminded, it
clutters every list, and it looks like the feature working.

**It will not close an obligation on an unrelated reply.** The model must say
*which* open item a message is about. When it does not, nothing moves. An
obligation wrongly left open costs one more nudge; one wrongly closed loses
the work silently, and nobody finds out until the deadline has gone.

**It will not move a finished obligation.** `next_state` raises on an illegal
move rather than ignoring it, and that exception is allowed to surface.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import re
from typing import cast

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.core import obligations as machine
from toktok.core.errors import NotFoundError, ValidationError
from toktok.core.ids import new_id
from toktok.db.models import Obligation, ObligationEvent
from toktok.logging import get_logger
from toktok.modules.obligations.schemas import passes

log = get_logger(__name__)

_NOISE = re.compile(r"[^a-z0-9 ]+")


def task_key(task: str) -> str:
    """A stable short key for "is this the same task".

    Case, punctuation and spacing are discarded first, so a second reading of
    the same meeting that comes back with "Build the frontend." rather than
    "build the frontend" is recognised as the task already tracked instead of
    becoming a duplicate the owner has to dismiss.

    Not a security boundary; it is a dedupe key, which is why a truncated
    digest is enough.
    """
    tidy = _NOISE.sub(" ", task.casefold()).strip()
    tidy = " ".join(tidy.split())
    return hashlib.blake2s(tidy.encode(), digest_size=8).hexdigest()


class ObligationService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # -- making them ------------------------------------------------------

    async def create(
        self,
        *,
        kind: str,
        owner_id: str,
        assigner_id: str | None,
        task: str,
        source_kind: str,
        source_id: str,
        conversation_id: str | None = None,
        deadline_at: dt.datetime | None = None,
        deadline_text: str | None = None,
        timezone: str = "Asia/Kolkata",
        evidence: str | None = None,
        confidence: float = 0.0,
        now: dt.datetime | None = None,
    ) -> Obligation | None:
        """One obligation, or `None` if this source already made one for them.

        The duplicate check is a query rather than a caught constraint error,
        because a retried worker job is an ordinary event and not an exception
        — and because the existing row is what the caller wants back anyway.

        An assignment starts at `waiting_for_response` even though nobody has
        agreed yet. That is the decision that makes "B has not answered"
        visible to A, which is the whole middle of the flow.
        """
        now = now or dt.datetime.now(dt.UTC)

        key = task_key(task)
        existing = await self.db.scalar(
            select(Obligation).where(
                Obligation.source_kind == source_kind,
                Obligation.source_id == source_id,
                Obligation.owner_id == owner_id,
                Obligation.task_key == key,
            )
        )
        if existing is not None:
            return None

        state: machine.State = (
            "waiting_for_response"
            if kind in ("assignment", "question")
            else "promised"
            if deadline_at is not None
            else "accepted"
        )

        obligation = Obligation(
            id=new_id(),
            kind=kind,
            state=state,
            task=task.strip()[:2000],
            task_key=key,
            owner_id=owner_id,
            assigner_id=assigner_id,
            waiting_ids=[assigner_id] if assigner_id and assigner_id != owner_id else [],
            source_kind=source_kind,
            source_id=source_id,
            conversation_id=conversation_id,
            deadline_at=deadline_at,
            deadline_text=deadline_text,
            timezone=timezone,
            evidence=evidence,
            confidence=confidence,
        )
        plan = machine.schedule_for(
            state=state,
            created_at=now,
            deadline_at=deadline_at,
            reminder_count=0,
            now=now,
        )
        obligation.next_reminder_at = plan.next_reminder_at
        self.db.add(obligation)
        await self.db.flush()

        await self._log(
            obligation,
            event="assigned" if assigner_id else "self_promised",
            from_state=None,
            to_state=state,
            actor="model",
            source_id=source_id,
            evidence=evidence,
            confidence=confidence,
        )
        log.info(
            "obligation.created",
            obligation_id=obligation.id,
            kind=kind,
            state=state,
            source=source_kind,
        )
        return obligation

    # -- moving them ------------------------------------------------------

    async def apply(
        self,
        obligation: Obligation,
        event: machine.Event,
        *,
        actor: str,
        actor_id: str | None = None,
        source_id: str | None = None,
        evidence: str | None = None,
        confidence: float | None = None,
        deadline_at: dt.datetime | None = None,
        deadline_text: str | None = None,
        now: dt.datetime | None = None,
    ) -> Obligation:
        """Move it, record why, and work out what happens next.

        Raises `IllegalTransitionError` for a move that does not exist. Deliberately
        not swallowed: a model deciding that a completed task has just been
        accepted is telling us something is wrong, and quietly ignoring it
        turns a visible bug into a slow drift in the data.
        """
        now = now or dt.datetime.now(dt.UTC)
        was = cast(machine.State, obligation.state)
        obligation.state = machine.next_state(was, event)

        # A deadline arriving with an acceptance is the whole difference
        # between `accepted` and `promised`, so it is applied before the
        # schedule is computed.
        if deadline_at is not None:
            obligation.deadline_at = deadline_at
        if deadline_text is not None:
            obligation.deadline_text = deadline_text

        if event in ("accepted", "promised") and obligation.accepted_at is None:
            obligation.accepted_at = now
        if obligation.state == "completed":
            obligation.completed_at = now
        if obligation.state in machine.TERMINAL:
            obligation.closed_at = now

        # Each phase counts its own reminders. Carrying the waiting-for-
        # response count into the deadline reminders would silence them.
        obligation.reminder_count = 0
        plan = machine.schedule_for(
            state=obligation.state,
            created_at=now,
            deadline_at=obligation.deadline_at,
            reminder_count=0,
            now=now,
        )
        obligation.next_reminder_at = plan.next_reminder_at

        await self.db.flush()
        await self._log(
            obligation,
            event=event,
            from_state=was,
            to_state=obligation.state,
            actor=actor,
            actor_id=actor_id,
            source_id=source_id,
            evidence=evidence,
            confidence=confidence,
        )
        log.info(
            "obligation.moved",
            obligation_id=obligation.id,
            # Not `event=`: structlog already takes that name for the message
            # itself, and passing it here is a TypeError at runtime.
            move=event,
            was=was,
            became=obligation.state,
            actor=actor,
        )
        return obligation

    async def apply_extraction(
        self,
        obligation: Obligation,
        *,
        kind: str,
        confidence: float,
        evidence: str | None,
        source_id: str,
        deadline_at: dt.datetime | None = None,
        deadline_text: str | None = None,
        now: dt.datetime | None = None,
    ) -> Obligation | None:
        """Apply a model reading to an obligation it says it is about.

        Returns `None` when nothing should happen — below threshold, an
        unmapped kind, or a move the machine does not allow from here. All
        three are ordinary and none of them is an error: most replies to a
        tracked message are not about the tracking.
        """
        if not passes(kind, confidence):
            return None

        # An acceptance carrying a deadline is a promise. The distinction is
        # what the two states are for, and it is decided here rather than by
        # the model, which should not have to know our vocabulary.
        event: machine.Event | None = {
            "acceptance": "promised" if deadline_at else "accepted",
            "promise": "promised",
            "completion": "completed",
            "cancellation": "cancelled",
        }.get(kind)
        if event is None:
            return None
        if not machine.can(cast(machine.State, obligation.state), event):
            return None

        return await self.apply(
            obligation,
            event,
            actor="model",
            source_id=source_id,
            evidence=evidence,
            confidence=confidence,
            deadline_at=deadline_at,
            deadline_text=deadline_text,
            now=now,
        )

    # -- what a person can do ---------------------------------------------

    async def complete(self, *, user_id: str, obligation_id: str) -> Obligation:
        """Either party may mark it done.

        The assigner as well as the owner, because the person waiting often
        knows first — they received the thing. The event log records which,
        so "who said this was finished" has an answer.
        """
        obligation = await self.for_user(user_id=user_id, obligation_id=obligation_id)
        return await self.apply(obligation, "completed", actor="person", actor_id=user_id)

    async def cancel(self, *, user_id: str, obligation_id: str) -> Obligation:
        obligation = await self.for_user(user_id=user_id, obligation_id=obligation_id)
        return await self.apply(obligation, "cancelled", actor="person", actor_id=user_id)

    async def snooze(self, *, user_id: str, obligation_id: str, minutes: int) -> Obligation:
        """Push the next reminder back without changing the state.

        Snoozing is not a transition: nothing about the obligation has
        changed, somebody simply cannot deal with it now. Recorded anyway,
        because a thing snoozed five times is a thing that is not going to
        happen and somebody should see that.
        """
        obligation = await self.for_user(user_id=user_id, obligation_id=obligation_id)
        if obligation.state in machine.TERMINAL:
            raise ValidationError("That is already finished.")
        now = dt.datetime.now(dt.UTC)
        obligation.next_reminder_at = now + dt.timedelta(minutes=minutes)
        await self.db.flush()
        await self._log(
            obligation,
            event="snoozed",
            from_state=obligation.state,
            to_state=obligation.state,
            actor="person",
            actor_id=user_id,
        )
        return obligation

    async def reassign(self, *, user_id: str, obligation_id: str, new_owner_id: str) -> Obligation:
        """Close this one and open its replacement.

        Not an edit of `owner_id`. The first person's history is theirs — they
        were asked, and they may have been nudged about it — and overwriting
        the column would quietly rewrite that.
        """
        original = await self.for_user(user_id=user_id, obligation_id=obligation_id)
        if original.state in machine.TERMINAL:
            raise ValidationError("That is already finished.")

        await self.apply(original, "reassigned", actor="person", actor_id=user_id)
        replacement = Obligation(
            id=new_id(),
            kind=original.kind,
            state="waiting_for_response",
            task=original.task,
            task_key=original.task_key,
            owner_id=new_owner_id,
            assigner_id=original.assigner_id or user_id,
            waiting_ids=original.waiting_ids,
            source_kind=original.source_kind,
            # Unique per (source, owner, task), so the replacement does not
            # collide with the original — a different owner is a different row.
            source_id=original.source_id,
            conversation_id=original.conversation_id,
            deadline_at=original.deadline_at,
            deadline_text=original.deadline_text,
            timezone=original.timezone,
            evidence=original.evidence,
            confidence=original.confidence,
        )
        now = dt.datetime.now(dt.UTC)
        replacement.next_reminder_at = machine.schedule_for(
            state="waiting_for_response",
            created_at=now,
            deadline_at=replacement.deadline_at,
            reminder_count=0,
            now=now,
        ).next_reminder_at
        self.db.add(replacement)
        await self.db.flush()
        await self._log(
            replacement,
            event="assigned",
            from_state=None,
            to_state="waiting_for_response",
            actor="person",
            actor_id=user_id,
            evidence=f"reassigned from {original.owner_id}",
        )
        return replacement

    # -- reading them -----------------------------------------------------

    async def for_user(self, *, user_id: str, obligation_id: str) -> Obligation:
        obligation = await self.db.get(Obligation, obligation_id)
        # 404 rather than 403: confirming that an obligation with this id
        # exists is itself a leak, the same rule recordings already follow.
        if obligation is None or user_id not in self._parties(obligation):
            raise NotFoundError("That no longer exists.")
        return obligation

    async def list_for(
        self, *, user_id: str, role: str = "mine", states: list[str] | None = None
    ) -> list[Obligation]:
        """What I owe, or what I am owed.

        Two questions rather than seven views. "Theirs" is the one the old
        model could not express at all, because a reminder has no assigner.
        """
        query = select(Obligation)
        if role == "theirs":
            query = query.where(Obligation.assigner_id == user_id)
        elif role == "mine":
            query = query.where(Obligation.owner_id == user_id)
        else:
            query = query.where(
                or_(Obligation.owner_id == user_id, Obligation.assigner_id == user_id)
            )
        if states:
            query = query.where(Obligation.state.in_(states))
        rows = await self.db.scalars(query.order_by(Obligation.created_at.desc()).limit(200))
        return list(rows)

    async def open_for(
        self, *, user_id: str, conversation_id: str | None = None
    ) -> list[Obligation]:
        """The live obligations a person is party to.

        This is what gets handed to the model as context, and it is the
        structural reason acceptance can be linked to an assignment at all.
        """
        query = select(Obligation).where(
            Obligation.state.in_(sorted(machine.LIVE)),
            or_(Obligation.owner_id == user_id, Obligation.assigner_id == user_id),
        )
        if conversation_id:
            query = query.where(Obligation.conversation_id == conversation_id)
        rows = await self.db.scalars(query.order_by(Obligation.created_at.desc()).limit(20))
        return list(rows)

    async def for_source(self, *, source_kind: str, source_id: str) -> list[Obligation]:
        """Everything one message or recording produced.

        No user filter here: the caller has already established the right to
        see the source, and one meeting's obligations belong to several
        different people by design.
        """
        rows = await self.db.scalars(
            select(Obligation)
            .where(
                Obligation.source_kind == source_kind,
                Obligation.source_id == source_id,
            )
            .order_by(Obligation.created_at)
        )
        return list(rows)

    async def events_for(self, obligation_id: str) -> list[ObligationEvent]:
        rows = await self.db.scalars(
            select(ObligationEvent)
            .where(ObligationEvent.obligation_id == obligation_id)
            .order_by(ObligationEvent.created_at)
        )
        return list(rows)

    async def due(self, *, now: dt.datetime, limit: int = 200) -> list[Obligation]:
        """Everything whose next reminder has come around."""
        rows = await self.db.scalars(
            select(Obligation)
            .where(
                Obligation.next_reminder_at.is_not(None),
                Obligation.next_reminder_at <= now,
                Obligation.state.in_(sorted(machine.LIVE)),
            )
            .order_by(Obligation.next_reminder_at)
            .limit(limit)
        )
        return list(rows)

    # -- internals --------------------------------------------------------

    @staticmethod
    def _parties(obligation: Obligation) -> set[str]:
        return {obligation.owner_id, *(obligation.waiting_ids or [])} | (
            {obligation.assigner_id} if obligation.assigner_id else set()
        )

    async def _log(
        self,
        obligation: Obligation,
        *,
        event: str,
        from_state: str | None,
        to_state: str,
        actor: str,
        actor_id: str | None = None,
        source_id: str | None = None,
        evidence: str | None = None,
        confidence: float | None = None,
    ) -> None:
        self.db.add(
            ObligationEvent(
                id=new_id(),
                obligation_id=obligation.id,
                event=event,
                from_state=from_state,
                to_state=to_state,
                actor=actor,
                actor_id=actor_id,
                source_id=source_id,
                evidence=evidence,
                confidence=confidence,
            )
        )
        await self.db.flush()

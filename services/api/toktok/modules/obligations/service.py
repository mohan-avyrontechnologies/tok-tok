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
from sqlalchemy.sql.elements import ColumnElement

from toktok.core import autonomy, named_places, who_was_meant
from toktok.core import obligations as machine

# The occurrence walker, shared with reminders rather than written twice.
# Free of the database and of any model, which is what makes sharing it
# possible — and what stops two tables disagreeing about when "every
# Monday at 9" next falls.
from toktok.core import reminders as rules
from toktok.core import task_triggers as triggers
from toktok.core.errors import NotFoundError, PermissionDeniedError, ValidationError
from toktok.core.ids import new_id
from toktok.db.models import Obligation, ObligationEvent, Place, Profile, Reminder, User
from toktok.logging import get_logger
from toktok.modules.contacts.naming import PeopleNaming
from toktok.modules.obligations.schemas import FenceOut, ViewItem, label_for, passes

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


def _require_what_the_trigger_needs(obligation: Obligation) -> None:
    """A trigger missing what it fires on never fires. Say so instead.

    A function because two callers need it, and both need it *after*
    everything else has been applied: `trigger` and `place_id` can arrive in
    the same request, and checking either as it lands would reject a legal
    pair. The table carries the place constraint — this exists so the answer
    is a sentence rather than an integrity error.

    Both halves are the same rule. A place trigger with no place and a time
    trigger with no deadline are both a reminder that is set and silent, and
    being told "that is set" when nothing will ever happen is worse than
    being refused.
    """
    trigger = triggers.trigger_of(obligation.trigger)
    if triggers.needs_place(trigger) and not obligation.place_id:
        raise ValidationError("Choose a place for a reminder that fires on arriving or leaving.")
    if triggers.needs_deadline(trigger) and obligation.deadline_at is None:
        raise ValidationError("Give this a time first, then it can remind you at the deadline.")


#: How soon a repeat of the same crossing is treated as the same arrival.
#:
#: Android delivers an enter event the moment a fence is registered around
#: somewhere the phone already is, so a phone that re-registers its fences —
#: on launch, on a foreground, after a reboot — reports arriving at a place it
#: never left. The client no longer re-registers an unchanged set, which stops
#: most of it; this stops the rest, including whatever other handsets do.
#:
#: Two minutes, which is longer than any burst of registrations and far
#: shorter than a real second arrival. The cost of being wrong in one
#: direction is a chase restarted for nothing — patience reset, the escalation
#: clock back to zero — and in the other, a genuine re-arrival inside two
#: minutes of leaving being treated as the same visit. The first is worse: it
#: is the difference between chase-until-done and chase-whenever-the-app-is-
#: opened.
RETRIGGER_WINDOW = dt.timedelta(minutes=2)


def is_party_to(user_id: str) -> ColumnElement[bool]:
    """Rows this person is on, as owner, assigner, or somebody owed it.

    The third was missing, and it was not a cosmetic gap. A promise made in a
    chat has no assigner — nobody handed the person the work — so a row that
    somebody else was waiting for matched none of these clauses and was
    invisible to them. They had to remember unaided that a promise had been
    made to them.

    One function rather than the same `or_` written out at each of the four
    places that needed it, because they have to agree: a row selected by the
    list query and not by the views query is a task that exists on one screen
    and not another.
    """
    return or_(
        Obligation.owner_id == user_id,
        Obligation.assigner_id == user_id,
        # `contains` rather than `any`: it compiles to the `@>` operator
        # with the column's own element type, so the comparison is bound as
        # `varchar[]` and needs no cast. `any(str)` is mistyped for a plain
        # ARRAY column and SQLAlchemy wants a ColumnElement there.
        Obligation.waiting_ids.contains([user_id]),
    )


def waiting_party(obligation: Obligation) -> str:
    """Who is owed an answer, or "" when nobody is.

    Lives here rather than in the engine because both need it and the engine
    already imports from this module — the other way round is a cycle, and a
    second copy is how two places come to disagree about who is waiting.

    The assigner first, then anybody else watching. A promise made unprompted
    has neither, and that absence is meaningful rather than missing data: there
    is no one to escalate to because no one asked.

    Never the owner, which the assigner clause used to allow. A task somebody
    assigned to themselves came back with themselves as the person waiting,
    and the sweep addresses that person in the second person about somebody
    else — so the owner was sent "Uday has not done this yet" about their own
    task, under their own name. `waiting_ids` already excluded the owner; now
    both halves agree.
    """
    if obligation.assigner_id and obligation.assigner_id != obligation.owner_id:
        return obligation.assigner_id
    waiting = [w for w in (obligation.waiting_ids or []) if w and w != obligation.owner_id]
    return waiting[0] if waiting else ""


class ObligationService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        # One policy read per owner per instance. A recording with four
        # action items calls `create` four times for the same person, and
        # asking the database the same question four times is the N+1 that
        # `_prefs_for` exists to avoid on the sweep side.
        self._policies: dict[str, machine.Policy] = {}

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
        importance: str = "normal",
        place_text: str | None = None,
        place_id: str | None = None,
        trigger: str = "none",
        # How it repeats, or None for the once-only thing almost everything
        # is. `deadline_at` is the *first* occurrence; every later one is
        # walked from it when the one before is ticked off.
        recurrence: rules.Recurrence | None = None,
        # What the reminder surface needs, and nothing else sets. All three
        # stay null for anything that did not come through `/v1/reminders`:
        # a reminder type on a task extracted from a meeting would be an
        # invention rather than a default. See the columns.
        reminder_type: str | None = None,
        source: str | None = None,
        language: str | None = None,
        # Whether this arrives as a suggestion awaiting a person's decision.
        #
        # Rarely passed now: the one case that needs it is derived below from
        # whether the task is about somebody else, and deriving it is the
        # point — see `on_somebody_else`. Left in the signature for a caller
        # that wants to propose something regardless of who it is about.
        #: Who it is for, in the words that were used, when the product
        #: could not settle which person that is — two Haris, or nobody
        #: called Hari.
        #:
        #: Forces `suggested`, below. A row whose *owner* is still a question
        #: must not be live: it sits with whoever was speaking, chasing
        #: nobody, reading "for Hari — which one? tap to pick".
        #: Who is owed this, beyond whoever assigned it.
        #:
        #: For a promise somebody made in a chat: no assigner, because nobody
        #: handed them the work, and one person waiting for it. `waiting_ids`
        #: was derived from `assigner_id` alone, so that case came out with
        #: nobody waiting and the person owed it saw nothing at all.
        owed_to: list[str] | None = None,
        for_text: str | None = None,
        suggested: bool = False,
        # Whether nobody was asked about this.
        #
        # Separate from `suggested` rather than derived from it, because the
        # two say different things and only one of them is about who decided.
        # A task somebody typed is also not `suggested`, and offering to
        # "undo" their own typing would be wrong about whose action it was.
        #
        # The two can now both be true, which they could not before. A task
        # heard about a colleague was *created automatically* — nobody was
        # asked, and the person whose recording it was can undo it — and it
        # is *also* waiting on the colleague's answer before it chases them.
        # Treating `suggested` as proof that nothing automatic had happened
        # would leave the only person able to unsay it without a button.
        auto: bool = False,
        now: dt.datetime | None = None,
    ) -> Obligation | None:
        """One obligation, or `None` if this source already made one for them.

        The duplicate check is a query rather than a caught constraint error,
        because a retried worker job is an ordinary event and not an exception
        — and because the existing row is what the caller wants back anyway.

        An assignment made deliberately — one person handing another a task
        through the API — starts at `waiting_for_response` even though nobody
        has agreed yet. That is the decision that makes "B has not answered"
        visible to A, which is the whole middle of the flow.

        An assignment nobody made deliberately starts at `suggested`, and
        that is the consent rule of the whole feature. See `on_somebody_else`
        below and the top of `core/autonomy.py`.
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

        # Heard about somebody else, and nobody chose to put it on their
        # list. This is the one thing in the product that still waits.
        #
        # Derived here rather than asked of the caller, because it is a
        # consent rule and a consent rule enforced by remembering to pass an
        # argument is a consent rule that will be missed. Both engine paths —
        # recordings and chat — set `assigner_id` to whoever was speaking and
        # `owner_id` to whoever the task is about, so the question "is this
        # about somebody other than the person it came from" is already
        # answered by the row.
        #
        # `auto` is part of it: a person who deliberately assigns somebody a
        # task through the API has made a decision, and turning that into a
        # proposal would be refusing to do what they asked.
        on_somebody_else = auto and assigner_id is not None and assigner_id != owner_id

        # A row that does not know whose it is cannot be live either.
        #
        # Different reason from `on_somebody_else`, same state. That one
        # waits on a person's consent; this one waits on the asker saying
        # which person. Both must schedule nothing — the second more
        # obviously so, since there is nobody to schedule for.
        unsettled = for_text is not None

        # The gate comes first and overrides everything below it.
        #
        # A suggestion has no schedule and no nudges, whatever its kind would
        # otherwise imply — the point is that nothing happens until a person
        # decides. `schedule_for` is still called below, and returns nothing
        # for this state, which is checked by a test rather than assumed here.
        state: machine.State = (
            "suggested"
            if (suggested or on_somebody_else or unsettled)
            else "waiting_for_response"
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
            # The assigner, or whoever was explicitly named as owed it.
            # Deduped and never the owner: a promise to yourself has nobody
            # waiting, and a row that lists its own owner as waiting would
            # nudge them twice for one thing.
            waiting_ids=[
                person
                for person in dict.fromkeys([assigner_id, *(owed_to or [])])
                if person and person != owner_id
            ],
            source_kind=source_kind,
            source_id=source_id,
            conversation_id=conversation_id,
            deadline_at=deadline_at,
            deadline_text=deadline_text,
            timezone=timezone,
            evidence=evidence,
            confidence=confidence,
            importance=machine.importance_of(importance),
            place_text=place_text,
            for_text=(for_text or "").strip()[:120] or None,
            place_id=place_id,
            trigger=triggers.trigger_of(trigger),
            reminder_type=reminder_type,
            source=source,
            language=language,
            freq=recurrence.freq if recurrence else None,
            interval=recurrence.interval if recurrence else 1,
            by_weekday=list(recurrence.by_weekday) if recurrence else [],
            by_monthday=recurrence.by_monthday if recurrence else None,
            at_hour=recurrence.hour if recurrence else 9,
            at_minute=recurrence.minute if recurrence else 0,
            # See the parameter. This used to be gated on `not suggested`,
            # on the reasoning that a proposal is not something that happened.
            # For a task about somebody else that is wrong twice over: it did
            # happen — a row now sits on their list — and the person it
            # happened to is not the person who caused it.
            auto_created_at=now if auto else None,
        )
        plan = machine.schedule_for(
            state=state,
            created_at=now,
            deadline_at=deadline_at,
            reminder_count=0,
            now=now,
            # "Remind me at six" speaks at six. See `at_deadline`.
            at_deadline=triggers.trigger_of(trigger) == "time",
            # And a task with neither a time nor a place starts asking after
            # this person's chosen delay rather than never — see
            # `machine.OPEN_TASK_CHOICES`.
            policy=await self._policy_for(owner_id),
            watched_place=triggers.needs_place(triggers.trigger_of(trigger)),
        )
        obligation.next_reminder_at = plan.next_reminder_at
        self.db.add(obligation)
        await self.db.flush()

        await self.log_event(
            obligation,
            # Which of the three this was. The audit log is what answers
            # "why is this on my list", and the three answers are different
            # enough to matter: somebody assigned it to you, you said it
            # yourself, or a model proposed it out of nowhere.
            #
            # Read off `assigner_id` rather than off `suggested`, which it
            # used to be. A task heard about a colleague is now *both* — an
            # assignment, and waiting on their answer — and the old condition
            # logged it as `self_promised`, which is the one description that
            # is false: they did not promise it, they have not seen it.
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
            if deadline_at != obligation.deadline_at:
                # A new deadline is a new heads-up for whoever is waiting.
                # Without this a repeating task would tell them about its
                # first occurrence and no other, because the column only ever
                # records that the one touch has gone out.
                obligation.waiting_lead_at = None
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
            at_deadline=triggers.trigger_of(obligation.trigger) == "time",
            policy=await self._policy_for(obligation.owner_id),
            watched_place=triggers.needs_place(triggers.trigger_of(obligation.trigger)),
        )
        obligation.next_reminder_at = plan.next_reminder_at

        await self.db.flush()
        await self.log_event(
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

    @staticmethod
    def rule_of(obligation: Obligation) -> rules.Recurrence | None:
        """The repeat rule on this row, or None for the once-only kind.

        Checked against the three literals rather than for truthiness, the
        same way `ReminderService.rule_of` does it: the column is a plain
        string, and a row carrying a `freq` this code no longer understands
        should read as "does not repeat" rather than being handed to the
        occurrence walker. The check constraint makes that unlikely; a
        rolled-back migration makes it possible.
        """
        freq = obligation.freq
        if freq not in ("daily", "weekly", "monthly"):
            return None
        return rules.Recurrence(
            freq=cast(rules.Frequency, freq),
            interval=obligation.interval,
            by_weekday=tuple(obligation.by_weekday or ()),
            by_monthday=obligation.by_monthday,
            hour=obligation.at_hour,
            minute=obligation.at_minute,
        )

    async def complete(self, *, user_id: str, obligation_id: str) -> Obligation:
        """Either party may mark it done.

        The assigner as well as the owner, because the person waiting often
        knows first — they received the thing. The event log records which,
        so "who said this was finished" has an answer.

        For a repeat this ticks off one occurrence and advances to the next,
        which is not the same act and must not be recorded as one. Completing
        Monday's standup is not the end of "every Monday" — treating it as
        the end is the most common way a recurring task disappears without
        anybody asking it to, and `completed` being terminal here is what
        would have made that the default.
        """
        obligation = await self.for_user(user_id=user_id, obligation_id=obligation_id)

        rule = self.rule_of(obligation)
        if rule is None or obligation.state not in machine.LIVE:
            return await self.apply(obligation, "completed", actor="person", actor_id=user_id)

        now = dt.datetime.now(dt.UTC)
        # Past the occurrence being ticked off, not merely past now. Somebody
        # ticking off Monday's standup on Sunday evening means "this one is
        # dealt with"; advancing from `now` would land on that very Monday
        # and the tick would appear to do nothing. For one already overdue,
        # `now` is the later of the two and skips what was missed. The same
        # rule the reminder sweep follows, because it is the same question.
        from_point = max(now, obligation.deadline_at or now)
        following = rules.next_occurrence(
            rule, after=from_point, zone=rules.resolve_zone(obligation.timezone)
        )
        # The chase counter belongs to one episode, and a new occurrence is a
        # new one. Carried over, a task nagged to its cap last week would
        # arrive at this week's occurrence already silent.
        obligation.nag_count = 0
        obligation.snoozed_until = None
        return await self.apply(
            obligation,
            "occurrence_completed",
            actor="person",
            actor_id=user_id,
            deadline_at=following,
            now=now,
        )

    async def cancel(self, *, user_id: str, obligation_id: str) -> Obligation:
        obligation = await self.for_user(user_id=user_id, obligation_id=obligation_id)
        return await self.apply(obligation, "cancelled", actor="person", actor_id=user_id)

    async def set_paused(self, *, user_id: str, obligation_id: str, paused: bool) -> Obligation:
        """Hold a repeating task without losing it, or start it again.

        Not a transition, so not routed through `apply`: nothing has happened
        to the commitment. The state is left exactly as it was — something
        `promised` comes back `promised` — which is the reason this is a
        column and not a state. Recorded in the event log anyway, because
        "why did this stop reminding me" has to have an answer and a silent
        field would not be one.

        Only a repeat can be held, which is the reminder rule and is kept
        rather than widened: holding a one-off indefinitely is cancelling it
        with extra steps, and the honest words for that are already on
        screen. The column itself is general, so widening later is a product
        decision rather than a migration.
        """
        obligation = await self.for_user(user_id=user_id, obligation_id=obligation_id)
        if obligation.state in machine.TERMINAL:
            raise ValidationError("That is already finished.")
        rule = self.rule_of(obligation)
        if rule is None:
            raise ValidationError("Only a repeating task can be paused.")

        now = dt.datetime.now(dt.UTC)
        if paused:
            obligation.paused_at = now
            # Nothing scheduled while it is held. The sweep also checks
            # `paused_at`, so this is belt and braces — but it is the half
            # that keeps the column honest: a held task with a reminder
            # still planned for Tuesday reads, to anybody looking at the
            # row, as a task that is going to speak on Tuesday.
            obligation.next_reminder_at = None
        else:
            obligation.paused_at = None
            # Catch up to the next real occurrence rather than firing for
            # every one that went by while it was held. Somebody who paused
            # a daily task for three weeks does not want twenty-one
            # notifications for agreeing to start it again.
            obligation.deadline_at = rules.next_occurrence(
                rule, after=now, zone=rules.resolve_zone(obligation.timezone)
            )
            obligation.nag_count = 0
            obligation.snoozed_until = None
            plan = machine.schedule_for(
                state=machine.state_of(obligation.state),
                created_at=now,
                deadline_at=obligation.deadline_at,
                reminder_count=0,
                now=now,
                at_deadline=triggers.trigger_of(obligation.trigger) == "time",
                policy=await self._policy_for(obligation.owner_id),
                watched_place=triggers.needs_place(triggers.trigger_of(obligation.trigger)),
            )
            obligation.reminder_count = 0
            obligation.next_reminder_at = plan.next_reminder_at

        await self.db.flush()
        await self.log_event(
            obligation,
            event="paused" if paused else "resumed",
            from_state=obligation.state,
            to_state=obligation.state,
            actor="person",
            actor_id=user_id,
        )
        log.info(
            "obligation.paused" if paused else "obligation.resumed",
            obligation_id=obligation.id,
            state=obligation.state,
        )
        return obligation

    async def accept(self, *, user_id: str, obligation_id: str) -> Obligation:
        """Yes, I will do this.

        The owner's alone to say, unlike `complete` — the person waiting can
        observe that something was delivered, but they cannot agree on
        somebody else's behalf, and an obligation accepted by the person who
        assigned it would be a record of consent that never happened.

        Until now this could only be inferred from a chat reply. A model
        reading "ok, will do" is right most of the time and this is what the
        rest of the time looks like: one tap, by the only person entitled to
        make it.
        """
        obligation = await self._owned_by(user_id=user_id, obligation_id=obligation_id)
        return await self.apply(obligation, "accepted", actor="person", actor_id=user_id)

    async def decline(self, *, user_id: str, obligation_id: str) -> Obligation:
        """No, I am not going to do this.

        Terminal, and deliberately distinct from `cancelled`. Cancelled means
        the reason for the task stopped existing; declined means somebody was
        asked and said no. Collapsing them would lose the only information
        anybody needs from this state — that the work is still undone and
        nobody is doing it — and the person waiting has to be able to tell
        "never mind" from "not me".

        The owner's alone, for the same reason as `accept`.
        """
        obligation = await self._owned_by(user_id=user_id, obligation_id=obligation_id)
        return await self.apply(obligation, "declined", actor="person", actor_id=user_id)

    async def _owned_by(self, *, user_id: str, obligation_id: str) -> Obligation:
        """The obligation, if this person is the one on the hook for it.

        `for_user` admits either party, which is right for completing and
        correcting. Accepting and declining are answers, and an answer given on
        somebody else's behalf is not an answer.
        """
        obligation = await self.for_user(user_id=user_id, obligation_id=obligation_id)
        if obligation.owner_id != user_id:
            raise PermissionDeniedError("Only the person asked can answer this.")
        return obligation

    async def update(
        self, *, user_id: str, obligation_id: str, fields: dict[str, object]
    ) -> Obligation:
        """Correct what the model read.

        The best training signal available, and the only honest answer to a
        wrong deadline. `fields` is already `exclude_unset`, so a key being
        absent means "leave it" and a key being null means "clear it" — the
        difference matters for `deadline_at`, where null is how somebody
        removes a deadline the model invented.

        Edits are logged like everything else. A deadline that moved is a
        thing people argue about later, and `updated` in the event log is the
        answer. Finished obligations are refused: editing the task of a
        completed thing rewrites history rather than correcting it.
        """
        obligation = await self.for_user(user_id=user_id, obligation_id=obligation_id)
        if obligation.state in machine.TERMINAL:
            raise ValidationError("That is already finished.")

        changed: list[str] = []
        if "task" in fields:
            task = cast(str, fields["task"])
            obligation.task = task
            # The idempotency key is derived from the task, so a corrected
            # task has to re-derive it or the next extraction of the same
            # sentence would be treated as a different obligation.
            obligation.task_key = task_key(task)
            changed.append("task")
        if "deadline_at" in fields:
            obligation.deadline_at = cast(dt.datetime | None, fields["deadline_at"])
            changed.append("deadline_at")
        if "deadline_text" in fields:
            obligation.deadline_text = cast(str | None, fields["deadline_text"])
            changed.append("deadline_text")
        if "importance" in fields:
            # Coerced, not trusted. This arrives from a client, and a value
            # outside the three would fail a check constraint on flush —
            # which is a 500 for what should be a corrected field.
            obligation.importance = machine.importance_of(fields["importance"])
            changed.append("importance")
        if "trigger" in fields:
            # Refused, not coerced. `trigger_of` turns anything unrecognised
            # into `none`, which is right for reading a column written by an
            # older version and wrong for a client request: it would answer
            # "saved" and then never fire. See `trigger_from_client`.
            chosen = triggers.trigger_from_client(fields["trigger"])
            if chosen is None:
                raise ValidationError("That is not a kind of reminder Tok-Tok knows.")
            obligation.trigger = chosen
            changed.append("trigger")
        if "place_id" in fields:
            obligation.place_id = cast(str | None, fields["place_id"])
            changed.append("place_id")
        if "place_text" in fields:
            obligation.place_text = cast(str | None, fields["place_text"])
            changed.append("place_text")

        # Checked after all four, because `trigger` and `place_id` can arrive
        # in the same request and either order of individual checks would
        # reject a legal pair. The table has the same constraint; this is here
        # so the answer is a sentence rather than an integrity error.
        _require_what_the_trigger_needs(obligation)

        if not changed:
            return obligation

        # A moved deadline changes what is due when, so the schedule is
        # rebuilt from it. Without this an obligation edited from "today" to
        # "next week" would keep nudging on the old plan.
        if "deadline_at" in fields:
            plan = machine.schedule_for(
                state=machine.state_of(obligation.state),
                created_at=obligation.created_at,
                deadline_at=obligation.deadline_at,
                reminder_count=obligation.reminder_count,
                now=dt.datetime.now(dt.UTC),
                at_deadline=triggers.trigger_of(obligation.trigger) == "time",
                policy=await self._policy_for(obligation.owner_id),
                watched_place=triggers.needs_place(triggers.trigger_of(obligation.trigger)),
            )
            obligation.next_reminder_at = plan.next_reminder_at

        await self.db.flush()
        await self.log_event(
            obligation,
            event="updated",
            from_state=obligation.state,
            to_state=obligation.state,
            actor="person",
            actor_id=user_id,
            evidence=", ".join(changed),
        )
        return obligation

    async def stop_asking(self, *, user_id: str, obligation_id: str) -> Obligation:
        """ "Never mind, I do not need this any more."

        The asker's exit from an unanswered question, and the second of the
        two the cadence has — the other is the person replying.

        Theirs alone. The chase exists because *they* asked, so they are the
        one entitled to call it off, and the person being chased already has
        the better exit: answering. Letting the awaited person end it would
        make the nudging switchable off by whoever is ignoring it.

        Lands on `cancelled`, which is the honest state and already means
        this: the reason for the thing stopped existing. Not `completed` —
        nothing was done — and not `dismissed`, which says the product
        misread a sentence when in fact it read it correctly and the asker
        changed their mind.
        """
        obligation = await self.for_user(user_id=user_id, obligation_id=obligation_id)
        if waiting_party(obligation) != user_id:
            raise PermissionDeniedError("Only the person waiting can stop asking about this.")
        if obligation.state in machine.TERMINAL:
            raise ValidationError("That is already finished.")
        return await self.apply(obligation, "cancelled", actor="person", actor_id=user_id)

    # -- which one of them did you mean ----------------------------------

    async def who_it_could_be(
        self, *, user_id: str, obligation_id: str
    ) -> tuple[Obligation, who_was_meant.Meant]:
        """The shortlist for a row that does not know whose task it is.

        Resolved live rather than read back from the row, and that is the
        reason the candidates were never stored: between the recording and
        the tap somebody may have been added to contacts, given an alias, or
        had their surname filled in — and any of those is exactly the thing
        that turns an unanswerable question into an obvious one.
        """
        obligation = await self.for_user(user_id=user_id, obligation_id=obligation_id)
        if not obligation.for_text:
            raise ValidationError("This task already knows who it is for.")
        return obligation, await PeopleNaming(self.db).settle_for(
            obligation.for_text, asked_by=obligation.owner_id
        )

    async def _policy_for(self, owner_id: str) -> machine.Policy:
        """This person's reminder policy, read once per service instance.

        Only two things in `Policy` are theirs: the quiet window, and how long
        a task with no time and no place waits before it starts asking.
        Everything else is how insistently the product chases, which is its
        own judgement and deliberately not a setting.

        Cached per instance because a recording with four action items calls
        `create` four times for one owner, and reading the same row four times
        to answer the same question is the N+1 that `_prefs_for` exists to
        avoid on the sweep side.

        Falls back to the default rather than raising on a missing user. A row
        whose owner has gone is already broken in a larger way, and resolving
        it to silence here would hide that.
        """
        if owner_id in self._policies:
            return self._policies[owner_id]
        row = (
            await self.db.execute(
                select(
                    User.quiet_hours_enabled,
                    User.quiet_start_hour,
                    User.quiet_end_hour,
                    User.open_task_reminders,
                ).where(User.id == owner_id)
            )
        ).first()
        policy = (
            machine.policy_for(
                quiet_hours_enabled=row[0],
                quiet_start_hour=row[1],
                quiet_end_hour=row[2],
                open_tasks=row[3],
            )
            if row is not None
            else machine.DEFAULT_POLICY
        )
        self._policies[owner_id] = policy
        return policy

    async def nicknames_for(self, *, user_id: str, people: list[str]) -> dict[str, str]:
        """Pass-through to `PeopleNaming`, so the router needs one dependency."""
        return await PeopleNaming(self.db).nicknames_for(owner_id=user_id, people=people)

    async def hand_over(
        self, *, user_id: str, obligation_id: str, to_user_id: str, remember: bool
    ) -> Obligation:
        """ "That Hari." Hands the task to the person who was meant.

        Only the owner, which here means only the person who said it. A row
        waiting on "which Hari" sits with whoever was speaking, so the owner
        *is* the asker — and nobody else is entitled to decide who a sentence
        they did not say was about.

        The person chosen has to be somebody the name could plausibly have
        meant. Re-derived rather than trusted from the request, like
        `AiRouterService.confirm_targets`: a client sending an arbitrary user
        id would otherwise be able to put a task on any account in the
        organisation, which is a worse hole than the guessing this replaced.

        Handing over goes through the ordinary consent gate. The row becomes
        theirs with the asker as assigner, stays `suggested`, and reaches
        them as something to accept — so picking the wrong Hari costs that
        Hari one tap on "Not mine" rather than a task they never agreed to.
        """
        obligation = await self.for_user(user_id=user_id, obligation_id=obligation_id)
        if obligation.owner_id != user_id:
            raise PermissionDeniedError("Only the person this came from can say who it is for.")
        if not obligation.for_text:
            raise ValidationError("This task already knows who it is for.")
        if obligation.state in machine.TERMINAL:
            raise ValidationError("That is already finished.")

        naming = PeopleNaming(self.db)
        meant = await naming.settle_for(obligation.for_text, asked_by=user_id)
        allowed = {one.candidate.target_id for one in meant.shortlist}
        if to_user_id not in allowed:
            raise ValidationError("That is not one of the people this could be.")

        said = obligation.for_text
        if remember:
            await naming.remember(owner_id=user_id, said=said, chosen_id=to_user_id)

        if to_user_id == user_id:
            # They meant themselves. Nothing to hand over and nobody to wait
            # for, so it becomes an ordinary task of theirs — which is also
            # the one answer that must not leave the row `suggested`, or it
            # would sit for ever waiting on its own owner to accept it.
            obligation.for_text = None
            obligation.assigner_id = None
            obligation.kind = "promise"
            obligation.waiting_ids = []
            return await self.apply(obligation, "accepted", actor="person", actor_id=user_id)

        obligation.owner_id = to_user_id
        obligation.assigner_id = user_id
        obligation.kind = "assignment"
        obligation.waiting_ids = [user_id]
        obligation.for_text = None
        # Left in `suggested`, deliberately. The question changes from "which
        # Hari" to "Hari, is this yours" — a different person's answer, and
        # the state happens to be right for both.
        await self.db.flush()
        await self.log_event(
            obligation,
            event="assigned",
            from_state=obligation.state,
            to_state=obligation.state,
            actor="person",
            actor_id=user_id,
            evidence=f'"{said}" is this person',
        )
        return obligation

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
        if obligation.state in machine.PROPOSED:
            # Refused, and this one is a safety check rather than a tidiness
            # one. A task waiting on somebody's Accept has no schedule at
            # all, and snoozing it would *write* one — `next_reminder_at` set
            # to an hour from now, which is all the sweep looks at. One tap
            # on the wrong button and a task nobody agreed to starts chasing
            # the person it was never agreed by.
            #
            # Nothing is being quieted here either way: the row is silent.
            raise ValidationError("Nothing is reminding you about this yet. Accept it first.")
        now = dt.datetime.now(dt.UTC)
        was = obligation.state
        obligation.next_reminder_at = now + dt.timedelta(minutes=minutes)
        # The one field both triggers consult. Without it a snoozed task
        # would be re-triggered by the next doorway it passed, because the
        # geofence path does not look at `next_reminder_at` — it asks whether
        # the task is asleep.
        obligation.snoozed_until = obligation.next_reminder_at

        # Snoozing a chase ends the chase. Otherwise it is not a transition:
        # nothing about the obligation has changed and somebody simply cannot
        # deal with it now.
        if was == "nagging":
            obligation.state = machine.next_state("nagging", "snoozed")
            obligation.nag_count = 0
            obligation.last_nag_at = None

        await self.db.flush()
        await self.log_event(
            obligation,
            event="snoozed",
            from_state=was,
            to_state=obligation.state,
            actor="person",
            actor_id=user_id,
        )
        return obligation

    # -- the confirmation gate --------------------------------------------

    async def confirm(
        self,
        *,
        user_id: str,
        obligation_id: str,
        fields: dict[str, object] | None = None,
    ) -> Obligation:
        """Agree to a suggestion, optionally correcting it on the way through.

        One call rather than an edit followed by a confirm, because "yes, and
        remind me when I get home" is one decision from the person's side and
        two requests would leave a window where a confirmed task has a trigger
        nobody has set yet.

        Only the owner may confirm. A suggestion raised from somebody else's
        recording is theirs to accept or throw away — the person whose meeting
        it was does not get to commit them to it.
        """
        obligation = await self.for_user(user_id=user_id, obligation_id=obligation_id)
        if obligation.state != "suggested":
            raise ValidationError("That is not waiting to be confirmed.")
        if obligation.owner_id != user_id:
            raise PermissionDeniedError("Only the person who owes this can confirm it.")

        if fields:
            # Through `update`, so the editable set and its validation live in
            # one place. It refuses terminal rows and `suggested` is not one.
            await self.update(user_id=user_id, obligation_id=obligation_id, fields=fields)

        _require_what_the_trigger_needs(obligation)

        return await self.apply(obligation, "confirmed", actor="person", actor_id=user_id)

    async def dismiss(self, *, user_id: str, obligation_id: str) -> Obligation:
        """ "This is not a task." Not a completion, and never counted as one.

        Its own state rather than `cancelled`, so that "what did I finish"
        and "what did the agent get wrong" stay different questions. See
        `machine.DONE`.

        It used to refuse anything that was not a suggestion, because
        dismissing was what you did to a card before it became real. Nothing
        is proposed any more and the card is gone — "Not a task" lives on the
        row — so this has to work on a live task, which is now the only kind
        there is.

        Still refused once the task has ended. "The agent got this wrong" is
        a judgement about something still standing; applied to work somebody
        already finished or called off it would rewrite their own decision,
        and the machine refuses the move anyway.
        """
        obligation = await self.for_user(user_id=user_id, obligation_id=obligation_id)
        if obligation.state in machine.TERMINAL:
            raise ValidationError("That is already finished.")
        if not machine.can(machine.state_of(obligation.state), "dismissed"):
            # Reachable for `waiting_for_response`: an assignment somebody
            # else owes is not the reader's to call a mistake. They can
            # cancel it, which says the work stopped mattering rather than
            # that it was never real.
            raise ValidationError("That one cannot be marked as not a task. Cancel it instead.")
        return await self.apply(obligation, "dismissed", actor="person", actor_id=user_id)

    async def undo(self, *, user_id: str, obligation_id: str) -> Obligation:
        """Reverse a task nobody asked for.

        The other half of acting without asking, and the half that makes it
        safe. A task created because a model was confident is a claim about
        what somebody said, and the person is the only one who can say the
        claim is wrong — so the cost of being wrong has to be one tap, every
        time, with no dialog and no explaining.

        Lands on `dismissed` rather than `cancelled`. Those answer different
        questions — work called off versus work never agreed to — and an
        automatic task the person never wanted belongs squarely in the
        second. It also keeps "what did the assistant get wrong" countable,
        which is the number worth watching as the thresholds move.

        Refused once the task has done anything: see
        `core/autonomy.py::can_undo` for why "undo" stops being the honest
        word, and for what replaces it. The message says so rather than
        saying no, because a person tapping a button that was on screen a
        moment ago deserves to know which of the two happened.

        Only the person whose words caused it, which is not always the owner.

        This was owner-only, and for a task heard about somebody else that is
        precisely the wrong person: the colleague it landed on has Accept and
        "Not mine", and the one with something to take back is whoever made
        the recording. Owner-only refused them and offered the button to the
        person who had nothing to undo.

        Still exactly one person, which is the part that matters. An undo is
        a claim that the sentence was misread, and only the person who said
        it can make that claim.
        """
        obligation = await self.for_user(user_id=user_id, obligation_id=obligation_id)
        if (obligation.assigner_id or obligation.owner_id) != user_id:
            raise PermissionDeniedError("Only the person this came from can undo it.")
        if not autonomy.can_undo(
            auto_created=obligation.auto_created_at is not None,
            state=obligation.state,
            reminder_count=obligation.reminder_count,
        ):
            raise ValidationError("This one is no longer new — cancel it or mark it done instead.")
        return await self.apply(obligation, "dismissed", actor="person", actor_id=user_id)

    async def fences(self, *, user_id: str) -> list[FenceOut]:
        """The places worth watching, and which edges matter at each.

        Only places with a live place-triggered task. A saved place nobody has
        tied a reminder to is a label rather than a fence, and handing it to
        the OS would cost battery for nothing — which matters more here than
        usual, because the whole argument for OS geofencing over watching
        positions is that it is nearly free.

        One query and one pass. The grouping is done here rather than in SQL
        because a place with both an arriving and a leaving task is one fence
        with two interesting edges, and expressing that as a `GROUP BY` with
        two conditional aggregates is harder to read than the loop.

        ## Capped, soonest first

        Android allows 100 geofences per app and crossing it is not graceful:
        the registration call fails outright, so a person past the limit
        would find that place reminders had stopped working altogether, with
        nothing in a bug report to say why.

        That ceiling was unreachable while every place was one somebody had
        deliberately saved. It stopped being unreachable when a place could
        come out of a sentence — so the cap arrives in the same change as
        named places, rather than after somebody hit it.

        Ordered by deadline, so the ones that survive are the ones that
        matter soonest. The alternative is whichever rows the database
        happened to return, which would make the feature depend on insertion
        order. Undated tasks sort last: a place reminder with no deadline is
        waiting for a door rather than a clock, and the dated ones are the
        ones with a reason to be urgent.
        """
        rows = await self.db.execute(
            select(Obligation.place_id, Obligation.trigger, Obligation.deadline_at, Place)
            .join(Place, Place.id == Obligation.place_id)
            .where(
                Obligation.owner_id == user_id,
                Obligation.state.in_(tuple(machine.LIVE)),
                Obligation.trigger.in_(("arrive", "leave")),
                Obligation.deleted_at.is_(None),
                # A held task is not worth a fence. The same argument as the
                # one above about places nobody tied a reminder to: watching
                # a boundary that cannot produce anything costs battery for
                # nothing, and it frees a slot against the hundred-fence
                # ceiling.
                Obligation.paused_at.is_(None),
            )
            # Soonest first, undated last, so the cap below keeps the right
            # ones and does not depend on the planner.
            .order_by(Obligation.deadline_at.asc().nulls_last())
        )

        by_place: dict[str, FenceOut] = {}
        for place_id, trigger, _deadline, place in rows:
            if place_id is None:
                continue
            fence = by_place.get(place_id)
            if fence is None:
                if len(by_place) >= named_places.FENCE_LIMIT:
                    # Said out loud rather than silently truncated. A cap
                    # nobody logs reads, three months later, as a place
                    # reminder that simply did not fire.
                    log.warning(
                        "obligations.fences_capped",
                        user_id=user_id,
                        limit=named_places.FENCE_LIMIT,
                        dropped_place=place_id,
                    )
                    continue
                fence = FenceOut(
                    place_id=place.id,
                    label=place.label,
                    latitude=place.latitude,
                    longitude=place.longitude,
                    radius_m=place.radius_m,
                )
                by_place[place_id] = fence
            if trigger == "arrive":
                fence.arrive = True
            elif trigger == "leave":
                fence.leave = True

        return list(by_place.values())

    async def delete(self, *, user_id: str, obligation_id: str) -> Obligation:
        """Take it off every list, without losing the row.

        Different from `cancel`, which is a state and stays visible under Done
        — "I called this off" is a thing people want to see. Deleting is the
        other thing, and it is why `deleted_at` is a timestamp rather than a
        state: a deleted completed task is still completed, and a deleted
        overdue one is still overdue. Being gone from the list is orthogonal
        to where it got to.

        Either party may delete it, and it only disappears for them... except
        that it does not: there is one row and one `deleted_at`, so a deleted
        obligation is gone for the assigner too. Said plainly here because it
        is a real limitation rather than a decision — per-person hiding needs
        a second table, and nobody has asked for it.

        Idempotent, like the reminder version and for the same reason.
        """
        obligation = await self.for_user(user_id=user_id, obligation_id=obligation_id)
        if obligation.deleted_at is None:
            obligation.deleted_at = dt.datetime.now(dt.UTC)
            # Nothing is scheduled for a row nobody can see. Belt and braces
            # next to the sweep's own filter: two ways of being excluded is
            # right for the one thing that would otherwise notify somebody
            # about a task they deleted.
            obligation.next_reminder_at = None
            await self.db.flush()
            await self.log_event(
                obligation,
                event="deleted",
                from_state=obligation.state,
                to_state=obligation.state,
                actor="person",
                actor_id=user_id,
            )
            log.info("obligation.deleted", obligation_id=obligation.id, was=obligation.state)
        return obligation

    async def delete_finished(self, *, user_id: str, since: dt.datetime) -> int:
        """Delete this person's finished obligations inside the Done window.

        Scoped to what the screen is showing, for the reason in the reminder
        version: a button that says "clear all done" must not also clear
        things nobody can see.
        """
        rows = await self.db.scalars(
            select(Obligation).where(
                is_party_to(user_id),
                Obligation.deleted_at.is_(None),
                Obligation.state.in_(("completed", "cancelled")),
            )
        )
        now = dt.datetime.now(dt.UTC)
        count = 0
        for obligation in rows:
            ended = obligation.closed_at or obligation.completed_at or obligation.created_at
            if ended < since:
                continue
            obligation.deleted_at = now
            obligation.next_reminder_at = None
            count += 1
        await self.db.flush()
        log.info("obligation.cleared_done", count=count)
        return count

    async def crossed(
        self,
        *,
        user_id: str,
        place_id: str,
        crossing: str,
        initial: bool = False,
        now: dt.datetime | None = None,
    ) -> list[Obligation]:
        """The phone detected a place crossing. Start chasing whatever cares.

        The phone decides *that* a boundary was crossed and the server decides
        what it means. That split is not an accident of layering: coordinates
        are never sent unless somebody shares them, so a server that worked
        out arrivals for itself would need a stream of positions to work them
        out from. `place-fences.ts` hands the boundaries to Android, which does the
        detecting; this holds the task rules.

        Returns the obligations that started chasing, so the caller can tell
        the phone what to say. An empty list is the common answer: most
        crossings concern no task at all.

        ## Already being somewhere is not arriving there

        `initial` means the phone is reporting where it already is. Android
        volunteers that the moment a fence is registered, and registering
        happens whenever the fence set changes — so setting a reminder for
        "near home" while at home produced an immediate enter, and the
        reminder went off in the kitchen.

        An initial report fires nothing and instead makes every task at that
        place wait for a departure. The next *arrival* then counts, which is
        what somebody meant by setting it. A departure clears the wait, and
        also still triggers anything set to fire on leaving — one crossing,
        two jobs.
        """
        now = now or dt.datetime.now(dt.UTC)
        # Narrowed here rather than typed at the boundary, because the value
        # arrives from a request body and "the client sent a word we do not
        # know" is a 422 with a sentence, not a schema the router can enforce
        # for us without duplicating the literal in three places.
        if crossing == "arrive":
            edge: triggers.Crossing = "arrive"
        elif crossing == "leave":
            edge = "leave"
        else:
            raise ValidationError("A crossing is either arriving or leaving.")

        candidates = await self.db.scalars(
            select(Obligation).where(
                Obligation.owner_id == user_id,
                Obligation.place_id == place_id,
                # Only what is still waiting to be done. A completed task at a
                # place somebody passes every day would otherwise fire for
                # ever.
                Obligation.state.in_(tuple(machine.LIVE)),
                Obligation.deleted_at.is_(None),
                # And nothing that is held. This is the important one of the
                # three `paused_at` checks: the phone can still be holding a
                # fence registered before the hold went on — fences are
                # handed to Android and re-fetched when the app next asks —
                # so without this a paused task fires the next time somebody
                # walks past its place, with nothing on screen to explain
                # why.
                Obligation.paused_at.is_(None),
            )
        )

        waiting = list(candidates)

        if initial and edge == "arrive":
            # Nothing fires, and everything here learns to wait. Recorded
            # rather than ignored because "the phone is inside this place" is
            # the one useful thing an initial report says, and it is what
            # makes the next arrival meaningful.
            for obligation in waiting:
                obligation.awaiting_exit = True
            await self.db.flush()
            log.info(
                "obligation.inside_at_registration",
                place_id=place_id,
                tasks=len(waiting),
            )
            return []

        started: list[Obligation] = []
        for obligation in waiting:
            if edge == "leave":
                # The departure this task was waiting for. Cleared before the
                # trigger check below, so a task set to fire on *leaving*
                # still fires on the same crossing that released it.
                obligation.awaiting_exit = False
            elif obligation.awaiting_exit:
                # Arriving somewhere the phone never left. This is the
                # duplicate that `_just_triggered` cannot catch, because it
                # can be hours later — a phone sitting at home all afternoon
                # re-registers its fences on every app launch.
                log.info(
                    "obligation.crossing_ignored",
                    obligation_id=obligation.id,
                    crossing=edge,
                    reason="has not left this place since the task was armed",
                )
                continue
            task = triggers.Task(
                trigger=triggers.trigger_of(obligation.trigger),
                place_id=obligation.place_id,
                deadline_at=obligation.deadline_at,
                snoozed_until=obligation.snoozed_until,
                # Anything in a live state has been agreed to by the person
                # who owes it. Every way out of `suggested` goes through a
                # person — confirm, accept, decline — and `suggested` is not
                # in `LIVE`, so a fence cannot fire for a task a colleague has
                # not answered yet.
                confirmed=True,
            )
            if not triggers.fires_on_crossing(task, crossing=edge, place_id=place_id, now=now):
                continue
            if not machine.can(machine.state_of(obligation.state), "triggered"):
                continue
            if await self._just_triggered(obligation, now=now):
                # The same arrival arriving twice. `triggered` from `nagging`
                # deliberately restarts the episode — a task triggered on the
                # way out this morning and again this evening should get its
                # full patience both times — and that is exactly why a
                # duplicate must not reach it.
                log.info(
                    "obligation.crossing_ignored",
                    obligation_id=obligation.id,
                    crossing=edge,
                    reason="already triggered moments ago",
                )
                continue

            moved = await self.apply(obligation, "triggered", actor="device", now=now)
            # The episode starts here, which is what makes a cap per-episode
            # rather than per-lifetime: a task triggered on the way out this
            # morning and again this evening gets its full patience both times.
            moved.nag_count = 0
            moved.last_nag_at = None
            moved.next_reminder_at = now
            started.append(moved)

        await self.db.flush()
        log.info(
            "obligation.crossing",
            place_id=place_id,
            crossing=edge,
            considered=len(started),
        )
        return started

    async def _just_triggered(self, obligation: Obligation, *, now: dt.datetime) -> bool:
        """Whether this task started chasing within the last two minutes.

        Read from the event log rather than from a column, because the log is
        already the record of when a trigger happened and a second copy of
        that fact could disagree with it. One query, and only for a row that
        is already `nagging` — every other state cannot be a duplicate.
        """
        if machine.state_of(obligation.state) != "nagging":
            return False

        last = await self.db.scalar(
            select(ObligationEvent.created_at)
            .where(
                ObligationEvent.obligation_id == obligation.id,
                ObligationEvent.event == "triggered",
            )
            .order_by(ObligationEvent.created_at.desc())
            .limit(1)
        )
        return last is not None and now - last < RETRIGGER_WINDOW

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
        await self.log_event(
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
            query = query.where(is_party_to(user_id))
        if states:
            query = query.where(Obligation.state.in_(states))
        rows = await self.db.scalars(query.order_by(Obligation.created_at.desc()).limit(200))
        return list(rows)

    async def open_for(
        self, *, user_id: str, conversation_id: str | None = None
    ) -> list[Obligation]:
        """The obligations a person is party to and has not finished with.

        This is what gets handed to the model as context, and it is the
        structural reason acceptance can be linked to an assignment at all.

        `PROPOSED` as well as `LIVE`, and that is the whole of how somebody
        accepts in a chat. A task heard about them is born `suggested` and
        chases nobody; replying "ok" is the obvious way to agree to it, and
        it is only readable as agreement if the model is told the row exists.
        Left out, the reply is read as a new commitment or as nothing, and
        the task sits unanswered next to the word that answered it.

        Deliberately not every state. `TERMINAL` rows are done being argued
        about, and handing twenty of them to a model is twenty more chances
        for it to reopen one.
        """
        query = select(Obligation).where(
            Obligation.state.in_(sorted(machine.LIVE | machine.PROPOSED)),
            is_party_to(user_id),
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

    @staticmethod
    def reminder_item(reminder: Reminder) -> ViewItem:
        """A self-set reminder, as the same kind of row.

        `state` borrows the reminder's status rather than inventing an
        obligation state for it, because a reminder genuinely has no owner and
        no assigner and pretending otherwise would put "Waiting for reply" on
        a note somebody wrote to themselves.
        """
        done = reminder.status == "completed"
        return ViewItem(
            id=reminder.id,
            source="reminder",
            title=reminder.title,
            state=reminder.status,
            state_label="Done" if done else "Reminder",
            deadline_at=reminder.due_at,
            role="self",
            kind=reminder.type,
            source_kind="message" if reminder.source_message_id else None,
            source_ref=reminder.source_message_id,
        )

    async def names_for(self, user_ids: set[str]) -> dict[str, str]:
        """Display names for a set of people, in one query.

        Every row in every view names the other party, so resolving these one
        at a time would be one request per row — which is the thing that makes
        a list screen feel slow no matter how fast the list query is.
        """
        wanted = {uid for uid in user_ids if uid}
        if not wanted:
            return {}
        rows = await self.db.execute(
            select(Profile.user_id, Profile.display_name).where(Profile.user_id.in_(wanted))
        )
        return {row.user_id: row.display_name for row in rows}

    async def place_labels(self, place_ids: set[str]) -> dict[str, str]:
        """What each of these places is called, in one query.

        Every kind of place, including `mentioned` — which is the whole
        reason this exists. The client's own list hides those deliberately,
        so a client resolving the label itself rendered a task tied to
        Manikonda as "When I arrive", with nowhere named at all.
        """
        wanted = {place_id for place_id in place_ids if place_id}
        if not wanted:
            return {}
        rows = await self.db.execute(select(Place.id, Place.label).where(Place.id.in_(wanted)))
        return {row.id: row.label for row in rows}

    def to_item(
        self,
        obligation: Obligation,
        *,
        user_id: str,
        names: dict[str, str],
        places: dict[str, str] | None = None,
    ) -> ViewItem:
        """One obligation, as a row.

        "The other party" is whoever the reader is not. An obligation the
        reader both owns and assigned — a promise to yourself, which the
        engine does create — has no other party, and `role` is `mine`
        because that is what a self-promise is.

        The same row is a different thing to each of the two people reading
        it, which is why `undoable` is computed per reader rather than stored.
        """
        mine = obligation.owner_id == user_id
        other = obligation.assigner_id if mine else obligation.owner_id
        if mine and not other:
            # A promise with nobody assigned but somebody owed it. The other
            # party is who is waiting — which is what makes "Theirs" readable
            # from both ends of a promise made in a chat.
            other = waiting_party(obligation) or None
        if other == user_id:
            other = None
        # Whose recording or message put this row here. The assigner when
        # there is one — both engine paths set it to whoever was speaking —
        # and otherwise the owner, which is the ordinary case of somebody's
        # own words about themselves.
        caused_by = obligation.assigner_id or obligation.owner_id
        return ViewItem(
            id=obligation.id,
            source="obligation",
            title=obligation.task,
            state=obligation.state,
            # The hold wins the label, because it is the thing that explains
            # the row. A held task shows "Promised" while never speaking
            # again, and a task that has silently stopped reminding somebody
            # is the one failure nobody reports — there is nothing to see.
            # `state` is untouched, so filters keep working.
            state_label="Paused" if obligation.paused_at else label_for(obligation.state),
            paused=obligation.paused_at is not None,
            deadline_at=obligation.deadline_at,
            other_party_id=other,
            other_party_name=names.get(other) if other else None,
            role="mine" if mine else "theirs",
            kind=obligation.kind,
            source_kind=obligation.source_kind,
            source_ref=obligation.source_id,
            conversation_id=obligation.conversation_id,
            importance=obligation.importance,
            trigger=obligation.trigger,
            place_id=obligation.place_id,
            place_text=obligation.place_text,
            place_label=(places or {}).get(obligation.place_id or ""),
            for_text=obligation.for_text,
            auto=obligation.auto_created_at is not None,
            # Resolved here rather than left to the clients. Two apps working
            # out "is undo still the word" from three fields is two chances
            # to answer it differently, and the one that gets it wrong shows
            # a button that 422s.
            #
            # Offered to whoever *caused* it, which is not always the owner.
            # This read `mine and …`, and for a task heard about somebody
            # else that is exactly inverted: the colleague it landed on gets
            # Accept and "Not mine", and the person whose recording put it
            # there is the one with something to take back. Reading it off
            # the owner gave the undo to the one person whose action there was
            # nothing to undo of.
            undoable=caused_by == user_id
            and autonomy.can_undo(
                auto_created=obligation.auto_created_at is not None,
                state=obligation.state,
                reminder_count=obligation.reminder_count,
            ),
        )

    async def views(
        self,
        *,
        user_id: str,
        end_of_today: dt.datetime,
        done_since: dt.datetime,
    ) -> dict[str, list[ViewItem]]:
        """The four views, as obligations only.

        The two instants arrive already resolved because midnight is a fact
        about the reader's timezone, and this service has no business knowing
        how that is worked out — `ReminderService.zone_for` already owns it.

        One boundary, not two: `today` wants everything due by tonight,
        including what was due last week, so the start of the day would only
        exclude rows that belong there. Overdue is not a separate view here
        for the same reason — it was one of the seven, and splitting "late"
        from "due" asks the reader to look in two places for one answer.

        `today` is deliberately three different things: due today, already
        overdue, and waiting on an answer with no deadline at all. They share
        a view because they share a question — what needs me now — and the
        third is the one the old model could not put anywhere, since a
        question nobody has answered has no due date to sort it by.
        """
        rows = await self.db.scalars(
            select(Obligation).where(
                is_party_to(user_id),
                # Deleted rows are gone from every view. The row still exists
                # for the audit trail and the uniqueness guard; it is simply
                # not somebody's work any more.
                Obligation.deleted_at.is_(None),
            )
        )
        obligations = list(rows)
        # Everybody any row might name, which includes whoever is owed one.
        #
        # Owner and assigner alone left a promise made in a chat anonymous
        # from the owner's side: there is no assigner, so `to_item` falls back
        # to the waiting party, and an id that is not in this map renders as
        # no name at all — a row in Theirs with nobody in it.
        names = await self.names_for(
            {o.owner_id for o in obligations}
            | {o.assigner_id or "" for o in obligations}
            | {person for o in obligations for person in (o.waiting_ids or [])}
        )
        places = await self.place_labels({o.place_id or "" for o in obligations})

        # Never appended to any more. Kept so the response keeps its shape
        # for a client one version behind — see `ObligationViewsResponse`.
        suggested: list[ViewItem] = []
        today: list[ViewItem] = []
        mine: list[ViewItem] = []
        theirs: list[ViewItem] = []
        done: list[ViewItem] = []

        for obligation in obligations:
            item = self.to_item(obligation, user_id=user_id, names=names, places=places)
            state = obligation.state
            deadline = obligation.deadline_at

            # A suggestion is now an ordinary row in both people's lists, and
            # the `suggested` bucket below is empty for everybody.
            #
            # It used to be a list of its own, shown only to the owner, and
            # both halves of that were right for what it then held: a model's
            # guess about your own tasks, which does not belong in the list
            # you read to know your commitments.
            #
            # It holds one thing now — a task heard about somebody else,
            # waiting on their answer — and for that, both halves are wrong.
            # The person it landed on needs it in Mine, because "Sharath says
            # you are sending the deck" is a question that needs them and
            # filing it in a side list is how it goes unanswered for a week.
            # And the person whose recording created it needs it in Theirs,
            # because they are the only one who can take it back, and a row
            # nobody can see is a row nobody can undo.
            #
            # It stays out of Today: `suggested` is not in `machine.LIVE`, so
            # the branch at the bottom skips it. Unanswered is not urgent.

            # A thing the person said was never a task appears nowhere.
            #
            # Not in Mine, which is what they are on the hook for — they have
            # just said they are not. And not in Done either: Done is what
            # happened, and `machine.DONE` is deliberately one element so
            # that "what did I finish" cannot be answered by counting
            # everything that stopped. The row stays in the database for the
            # audit trail and the dedupe guard, like a deleted one.
            #
            # This was wrong before any of it was automatic. `dismissed` is
            # terminal, but the filter below names two states explicitly
            # rather than asking the machine, so a dismissed suggestion fell
            # through into Mine and sat there as an outstanding commitment —
            # the one thing a list of outstanding work must never contain.
            # Undo made it impossible to miss: every undone task left a ghost
            # of itself in the list it had just been removed from.
            if state == "dismissed":
                continue

            # Finished work goes to Done, or nowhere once it is old enough.
            # `continue` rather than falling through, because falling through
            # put a task completed five weeks ago back under Mine — still
            # listed as owed, for ever, which is the one thing a list of
            # outstanding work must never do.
            if state in {"completed", "cancelled"}:
                closed = obligation.closed_at or obligation.completed_at or obligation.created_at
                if closed >= done_since:
                    done.append(item)
                continue

            # "Not mine", from the person who said it.
            #
            # They answered, and the answer was no. Leaving it in their own
            # Mine would be a list of outstanding work containing the one
            # thing they have just said is not their work — and it is about
            # to become the common case, because declining used to need a
            # deliberate API call and is now a button on every unanswered
            # row. The row vanishing from their list *is* the feedback that
            # the tap registered, which is how "Not a task" already behaves.
            #
            # It stays in the other person's Theirs, below, which is the half
            # that matters: they asked, somebody said no, and that is the one
            # fact they need. Not filed as Done either — see the next
            # comment.
            if state == "declined" and item.role == "mine":
                continue

            # Everything still open, plus the endings that stay *visible* —
            # `unacknowledged`, `abandoned`, `declined`, `reassigned`. Those
            # keep their place rather than being filed as Done, because Done
            # means "what happened" and nobody ever replying did not happen.
            (mine if item.role == "mine" else theirs).append(item)

            # Only the owner is told a thing "needs me now". The assigner is
            # waiting, which is what Theirs is for — putting it in their Today
            # as well would make somebody else's deadline look like a task of
            # their own.
            if item.role != "mine" or state not in machine.LIVE:
                continue
            if state in {"overdue", "waiting_for_response"} or (
                deadline is not None and deadline < end_of_today
            ):
                today.append(item)

        return {
            "suggested": suggested,
            "today": today,
            "mine": mine,
            "theirs": theirs,
            "done": done,
        }

    async def events_for(self, obligation_id: str) -> list[ObligationEvent]:
        rows = await self.db.scalars(
            select(ObligationEvent)
            .where(ObligationEvent.obligation_id == obligation_id)
            .order_by(ObligationEvent.created_at)
        )
        return list(rows)

    async def due(self, *, now: dt.datetime, limit: int = 200) -> list[Obligation]:
        """Everything whose next reminder has come around.

        Deleted rows are excluded here as well as from the views, and this is
        the half that matters more: a row missing from a list is cosmetic,
        while a row the sweep still picks up is a notification about
        something somebody deleted.
        """
        rows = await self.db.scalars(
            select(Obligation)
            .where(
                Obligation.deleted_at.is_(None),
                # Held tasks say nothing. `set_paused` also clears
                # `next_reminder_at`, so this is the second lock on the same
                # door — and the one that holds if anything else re-plans the
                # schedule while the hold is on, which `update` does whenever
                # a deadline is edited.
                Obligation.paused_at.is_(None),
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

    async def log_event(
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
        """Append to the record of why this obligation is where it is.

        Public rather than private because the engine writes here too. A
        transition this service did not perform still has to be explainable
        — `reattributed` is not a state change, it is a change of whose task
        it is, and an obligation whose owner changed with nothing in the log
        saying so is the kind of thing nobody can later account for.
        """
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

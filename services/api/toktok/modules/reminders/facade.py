"""The reminder surface, implemented against `obligations`.

Item 7, stage 4b. `ReminderService` dispatches here for any row that lives in
the obligation table, and keeps its own code for the rows still in
`reminders`. Both produce the same `ReminderOut`, which is the promise the
whole exercise is conditioned on: no client breaks.

## Why two implementations at once, rather than one after the migration

Because the production rows have not moved yet. A facade that read only
obligations would make every reminder somebody already set disappear, and the
data migration is deliberately the *last* thing to run — on a Neon branch
first, and not in production without being asked. So reads are a union of the
two tables until that has happened, writes go here, and stage 7 removes the
other half once there is nothing left in it.

The union is also why these are functions over a passed-in row rather than a
service with its own loading: `ReminderService.load` has already decided
which table the id belongs to, and deciding twice is how the two halves would
come to disagree about who owns a row.

## What a reminder is, as an obligation

A `time`-triggered promise to oneself: no assigner, nobody waiting,
`deadline_at` holding the moment it fires, `source_kind='reminder'` marking
it as having come through this surface. The trigger is the load-bearing part
— see `as_obligations` for why `time` and not the deadline machinery.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import Select, or_, select

from toktok.core import obligations as machine
from toktok.core import reminders as rules
from toktok.core.errors import NotFoundError, ValidationError
from toktok.core.ids import new_id
from toktok.db.models import Obligation
from toktok.logging import get_logger
from toktok.modules.obligations.service import ObligationService, task_key
from toktok.modules.reminders import as_obligations as mapping
from toktok.modules.reminders.schemas import RecurrenceIn, RecurrenceOut, ReminderOut

log = get_logger(__name__)


def owned(user_id: str) -> Select[tuple[Obligation]]:
    """Every read of the facade's rows starts here.

    The same discipline `ReminderService._owned` keeps for the other table:
    one place that filters by owner and excludes deleted rows, so both are
    checkable rather than remembered.

    `source_kind` is the other half of it. Without that filter this surface
    would show every obligation in the table — including work somebody else
    assigned, which has an assigner, a waiting party and an escalation path
    that `ReminderOut` cannot express.
    """
    return select(Obligation).where(
        Obligation.owner_id == user_id,
        Obligation.source_kind == mapping.SOURCE,
        Obligation.deleted_at.is_(None),
    )


def listed(user_id: str, *, include_done: bool = False) -> Select[tuple[Obligation]]:
    """What the list endpoint shows.

    "Live" is `machine.LIVE` plus the two endings that stay visible, which is
    what this surface reports as `pending` — see the module docstring in
    `as_obligations`. A reminder that was given up on chasing is still on
    somebody's list, exactly as an unacknowledged one is today.
    """
    query = owned(user_id)
    if include_done:
        return query
    return query.where(Obligation.state.in_(sorted(machine.LIVE | machine.GIVEN_UP)))


async def create(
    service: ObligationService,
    *,
    user_id: str,
    title: str,
    due_at: dt.datetime,
    timezone: str,
    recurrence: rules.Recurrence | None,
    reminder_type: str,
    source: str,
    source_transcript: str | None,
    language: str | None,
    place_id: str | None = None,
    trigger: str | None = None,
    heading_to: str | None = None,
    now: dt.datetime,
) -> Obligation:
    """A reminder, as a time-triggered promise to oneself.

    `confidence` is 1.0 because a person said this in as many words; the
    field means "how sure was the reading" and there was no reading. Their
    words go in `evidence`, which is where "why am I being reminded about
    this" is answered for every other row in the table.
    """
    created = await service.create(
        kind="promise",
        owner_id=user_id,
        assigner_id=None,
        task=title,
        source_kind=mapping.SOURCE,
        # A fresh id rather than anything derived from the title. The
        # obligation dedupe key is (source_kind, source_id, owner, task), and
        # a derived id would make "call the bank" un-settable twice for ever
        # — which is a decision, not a double submit. The one-minute window
        # in `ReminderService.create` is what catches actual double submits.
        source_id=new_id(),
        deadline_at=due_at,
        timezone=timezone,
        evidence=source_transcript,
        confidence=1.0,
        # A place reminder is watched by a fence and a timed one by the
        # clock. `time` means "speak at the deadline", which is what a
        # reminder with a time is; `arrive` and `leave` mean the doorway, and
        # for those the deadline is the far-future instant this surface has
        # always used for a place reminder and is never reached.
        trigger=trigger or "time",
        place_id=place_id,
        # The journey, as words. There is no trigger for it — a geofence
        # answers "are they near this circle" and knows nothing about routes
        # — so it is kept where the reason for a task is kept, and shown.
        # Dropping it would narrow "near Aminpur on the way home" to "near
        # Aminpur, ever" without the person being able to see that happen.
        place_text=heading_to or None,
        recurrence=recurrence,
        reminder_type=reminder_type,
        source=source,
        language=language,
        now=now,
    )
    if created is None:
        # Unreachable: the dedupe above keys on a source_id that was just
        # generated. Raised rather than asserted because a None returned
        # from here would otherwise surface as a 500 three frames away.
        raise ValidationError("That reminder could not be created. Try again.")
    log.info(
        "reminders.created_as_obligation",
        obligation_id=created.id,
        recurring=recurrence is not None,
        source=source,
    )
    return created


async def recent_duplicate(
    service: ObligationService,
    *,
    user_id: str,
    title: str,
    window: dt.timedelta,
    now: dt.datetime,
) -> Obligation | None:
    """The same reminder set seconds ago, if there is one.

    The reminders table's guard, applied to the new storage. Matched on the
    task and a time window rather than on `due_at`, because the duplicates
    found in production had *different* due times — each computed "in twelve
    minutes" from its own arrival — so comparing instants would have missed
    exactly the case it exists for.

    `task_key` rather than the raw string, so "Call the bank." and "call the
    bank" are recognised as the same double submit. That is the key the
    obligation table already uses for this question.
    """
    found: Obligation | None = await service.db.scalar(
        owned(user_id)
        .where(
            Obligation.task_key == task_key(title),
            Obligation.state.in_(sorted(machine.LIVE)),
            Obligation.created_at >= now - window,
        )
        .order_by(Obligation.created_at.desc())
        .limit(1)
    )
    return found


async def matching(
    service: ObligationService, *, user_id: str, text: str, limit: int
) -> list[Obligation]:
    """Live reminders whose words contain this phrase.

    For "cancel my six o'clock reminder", which has to keep finding the new
    rows as well as the old ones or it silently stops working for anything
    created from today.
    """
    rows = await service.db.scalars(
        owned(user_id)
        .where(
            Obligation.state.in_(sorted(machine.LIVE | machine.GIVEN_UP)),
            Obligation.task.ilike(f"%{text}%"),
        )
        .order_by(Obligation.deadline_at.asc().nulls_last())
        .limit(limit)
    )
    return list(rows)


async def _revive_if_given_up(
    service: ObligationService, obligation: Obligation, *, user_id: str
) -> Obligation:
    """Bring back a row this surface reports as pending.

    `abandoned` and `unacknowledged` are terminal in the machine and
    `pending` here, because the reminder vocabulary has no word for "given
    up on chasing" and the other three words would each claim something
    untrue. A client acting on such a row is therefore acting on something
    the machine considers finished, and the honest reading of that tap is
    "no, this is still live".
    """
    if obligation.state not in machine.GIVEN_UP:
        return obligation
    return await service.apply(obligation, "revived", actor="person", actor_id=user_id)


async def update(
    service: ObligationService,
    obligation: Obligation,
    *,
    user_id: str,
    title: str | None,
    due_at: dt.datetime | None,
    timezone: str | None,
    recurrence: RecurrenceIn | None,
    clear_recurrence: bool,
    now: dt.datetime,
) -> Obligation:
    """Correct a reminder, with the reminder surface's own rules.

    Not routed through `ObligationService.update`: that one refuses finished
    rows, and this surface deliberately brings a completed reminder back when
    somebody edits its time — "the user is plainly still interested in it".
    It also knows nothing about recurrence, which is most of what can be
    edited here.
    """
    if mapping.status_of(obligation) == "cancelled":
        raise ValidationError("That reminder was cancelled. Create a new one.")

    obligation = await _revive_if_given_up(service, obligation, user_id=user_id)
    changed: list[str] = []

    if title is not None:
        cleaned = title.strip()
        if not cleaned:
            raise ValidationError("A reminder needs something to say.")
        obligation.task = cleaned[: rules.MAX_TITLE_LENGTH]
        # The dedupe key is derived from the words, so a corrected title has
        # to re-derive it or the next double submit of the new words would
        # not be recognised as one.
        obligation.task_key = task_key(obligation.task)
        changed.append("title")

    if timezone:
        obligation.timezone = timezone
        changed.append("timezone")

    if clear_recurrence:
        obligation.freq = None
        obligation.by_weekday = []
        obligation.by_monthday = None
        obligation.interval = 1
        changed.append("recurrence")
    elif recurrence is not None:
        obligation.freq = recurrence.freq
        obligation.interval = recurrence.interval
        obligation.by_weekday = list(recurrence.by_weekday)
        obligation.by_monthday = recurrence.by_monthday
        obligation.at_hour = recurrence.hour
        obligation.at_minute = recurrence.minute
        obligation.deadline_at = rules.next_occurrence(
            rules.Recurrence(
                freq=recurrence.freq,
                interval=recurrence.interval,
                by_weekday=tuple(recurrence.by_weekday),
                by_monthday=recurrence.by_monthday,
                hour=recurrence.hour,
                minute=recurrence.minute,
            ),
            after=now,
            zone=rules.resolve_zone(obligation.timezone),
            inclusive=True,
        )
        changed.append("recurrence")

    if due_at is not None:
        when = due_at.astimezone(dt.UTC)
        if when <= now:
            raise ValidationError("That time has already passed. Pick a time in the future.")
        obligation.deadline_at = when
        # Editing the time of a repeating reminder moves the rule with it,
        # otherwise the change lasts one cycle and then silently reverts —
        # which people report as "it went back on its own".
        local = when.astimezone(rules.resolve_zone(obligation.timezone))
        obligation.at_hour = local.hour
        obligation.at_minute = local.minute
        # An explicit new time supersedes a snooze.
        obligation.snoozed_until = None
        changed.append("due_at")

    # Editing a reminder that had been completed or held brings it back: the
    # person is plainly still interested in it.
    if due_at or recurrence:
        if obligation.paused_at is not None:
            obligation.paused_at = None
            changed.append("resumed")
        if obligation.state in machine.DONE:
            obligation.state = "accepted"
            obligation.completed_at = None
            obligation.closed_at = None
            changed.append("reopened")

    if not changed:
        return obligation

    plan = machine.schedule_for(
        state=machine.state_of(obligation.state),
        created_at=obligation.created_at,
        deadline_at=obligation.deadline_at,
        reminder_count=0,
        now=now,
        # Always, for a row of this surface: a reminder speaks at its moment.
        at_deadline=True,
    )
    obligation.reminder_count = 0
    obligation.next_reminder_at = plan.next_reminder_at
    await service.db.flush()
    await service.log_event(
        obligation,
        event="updated",
        from_state=obligation.state,
        to_state=obligation.state,
        actor="person",
        actor_id=user_id,
        evidence=", ".join(changed),
    )
    log.info("reminders.updated_as_obligation", obligation_id=obligation.id)
    return obligation


async def snooze(
    service: ObligationService,
    obligation: Obligation,
    *,
    user_id: str,
    minutes: int,
    now: dt.datetime,
) -> Obligation:
    """Remind me again in this many minutes.

    From now, not from the time it was already due: snoozing something that
    fired forty minutes ago by ten has to mean ten minutes from now, or it
    fires again immediately.

    `deadline_at` moves with it, which would be wrong for an obligation whose
    deadline is somebody else's expectation and is right for this one: a
    `time`-triggered reminder's deadline *is* the moment it speaks, so
    leaving it behind would snooze the notification and not the reminder.
    """
    if mapping.status_of(obligation) == "cancelled":
        raise ValidationError("That reminder was cancelled.")

    obligation = await _revive_if_given_up(service, obligation, user_id=user_id)
    when = now + dt.timedelta(minutes=minutes)
    obligation.deadline_at = when
    obligation.snoozed_until = when
    obligation.next_reminder_at = when
    # Out of the chase and back to agreed, which is what stops the cadence
    # without pretending the thing is finished. The trigger can fire again.
    if machine.can(machine.state_of(obligation.state), "snoozed"):
        return await service.apply(obligation, "snoozed", actor="person", actor_id=user_id, now=now)
    await service.db.flush()
    await service.log_event(
        obligation,
        event="snoozed",
        from_state=obligation.state,
        to_state=obligation.state,
        actor="person",
        actor_id=user_id,
    )
    return obligation


async def complete(
    service: ObligationService, obligation: Obligation, *, user_id: str
) -> Obligation:
    """Done — and for a repeat, on to the next occurrence.

    The advance is `ObligationService.complete`'s own doing, which is the
    point of having built stage 2: both surfaces tick off one occurrence of
    a repeat the same way, through the same function.
    """
    obligation = await _revive_if_given_up(service, obligation, user_id=user_id)
    return await service.complete(user_id=user_id, obligation_id=obligation.id)


async def cancel(service: ObligationService, obligation: Obligation, *, user_id: str) -> Obligation:
    """Called off, and still visible under Done.

    Idempotent in the way the reminders table is: cancelling something
    already finished is a second tap, not an error. An ending that is not
    `cancelled` is left alone rather than overwritten — "I did this" must not
    become "I called this off" because somebody tapped the wrong row twice.
    """
    if obligation.state in machine.GIVEN_UP:
        obligation = await _revive_if_given_up(service, obligation, user_id=user_id)
    if obligation.state not in machine.LIVE:
        return obligation
    return await service.cancel(user_id=user_id, obligation_id=obligation.id)


async def delete(service: ObligationService, *, obligation_id: str, user_id: str) -> Obligation:
    """Off every list for good, without losing the row.

    Deliberately not routed through `owned`, which excludes deleted rows:
    this is the one operation whose subject may already be one, and a second
    tap has to answer "yes, it is gone" rather than 404. Ownership is still
    checked, which is what `owned` is for.
    """
    obligation = await service.db.scalar(
        select(Obligation).where(
            Obligation.id == obligation_id,
            Obligation.owner_id == user_id,
            Obligation.source_kind == mapping.SOURCE,
        )
    )
    if obligation is None:
        raise NotFoundError("That reminder no longer exists.")
    if obligation.deleted_at is None:
        obligation.deleted_at = dt.datetime.now(dt.UTC)
        # Nothing scheduled for a row nobody can see. Without this the sweep
        # also has to remember to exclude it, and `due` does — this is the
        # second lock, for the same reason the pause has two.
        obligation.next_reminder_at = None
        await service.db.flush()
        log.info(
            "reminders.deleted_as_obligation",
            obligation_id=obligation.id,
            was=obligation.state,
        )
    return obligation


async def delete_finished(
    service: ObligationService, *, user_id: str, since: dt.datetime, now: dt.datetime
) -> int:
    """Clear what the Done view is showing, and nothing older.

    Deleting rows somebody cannot see is the one way a "clear what is on
    screen" button can be alarming.
    """
    rows = await service.db.scalars(
        owned(user_id).where(
            or_(
                Obligation.state.in_(sorted(machine.DONE)),
                Obligation.state.in_(sorted(mapping.CALLED_OFF)),
            )
        )
    )
    count = 0
    for obligation in rows:
        ended = obligation.completed_at or obligation.closed_at or obligation.deadline_at
        if ended is None or ended < since:
            continue
        obligation.deleted_at = now
        obligation.next_reminder_at = None
        count += 1
    await service.db.flush()
    log.info("reminders.cleared_done_as_obligations", count=count)
    return count


def to_out(obligation: Obligation, *, due_label: str) -> ReminderOut:
    """One obligation, as a reminder.

    `due_label` is passed in rather than computed here because rendering it
    needs the clock and the zone resolution that `ReminderService` already
    owns — and two places formatting "Tomorrow · 10:00 AM" is two chances to
    disagree about which day it is.
    """
    rule = mapping.rule_of(obligation)
    return ReminderOut(
        id=obligation.id,
        title=obligation.task,
        due_at=mapping.due_at_of(obligation),
        timezone=obligation.timezone,
        status=mapping.status_of(obligation),
        type=mapping.type_of(obligation),
        recurrence=(
            None
            if rule is None
            else RecurrenceOut(
                freq=rule.freq,
                interval=rule.interval,
                by_weekday=list(rule.by_weekday),
                by_monthday=rule.by_monthday,
                hour=rule.hour,
                minute=rule.minute,
                label=rule.describe(),
            )
        ),
        due_label=due_label,
        snoozed=mapping.snoozed(obligation),
        last_fired_at=obligation.last_nag_at,
        fire_count=obligation.fire_count,
        completed_at=obligation.completed_at,
        source=mapping.manner_of(obligation),
        language=obligation.language,
        created_at=obligation.created_at,
    )

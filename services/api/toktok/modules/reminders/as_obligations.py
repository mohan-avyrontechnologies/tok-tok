"""An obligation, seen through the reminder surface.

Item 7, stage 4b. `/v1/reminders` is becoming a facade: new reminders land in
`obligations`, and this is the translation in one readable place rather than
spread across eleven endpoints.

## Why a translation at all, rather than one shape

The two tables answer different questions and the reminder surface is the
narrower of the two. An obligation knows who assigned it, who is waiting, how
confident the model was and which of fourteen states it is in. A reminder has
a title, a time, and four statuses. Going one way is lossless and going back
is not — so this module only goes one way, and says where the loss is.

## The two mappings worth arguing about

**`trigger="time"`.** A reminder fires *at* its moment. An obligation with a
deadline is nudged *before* it — twenty-four hours, two hours, fifteen
minutes — and goes quietly overdue when it passes. Those are different
things, and the obligation table already has the right one: a `time` trigger
means "at this instant, start chasing", which is exactly what somebody who
said "remind me at six" asked for. So a reminder is a `time`-triggered
obligation and nothing new had to be invented.

**The four statuses.** `pending`, `completed`, `cancelled`, `paused` have to
cover fourteen states. Three groups are easy. The argument is over
`abandoned` and `unacknowledged`, which are endings that *stay visible* —
they stop chasing without pretending the work went away. The reminder
vocabulary has no word for that. Calling them `cancelled` would claim
somebody called the thing off, and `completed` would claim they did it. Both
are false, so they report as `pending`: still outstanding, still in the
list, still actionable. That is the truthful one of the four, and it matches
what the reminders table does today with a reminder that fired weeks ago and
was never acknowledged — it stays pending in the `overdue` bucket.

Reporting them as `pending` means a client may act on one, and the state
machine treats both as terminal. `machine.revive` exists for that: acting on
a given-up row through this surface brings it back first. See the note
there.
"""

from __future__ import annotations

import datetime as dt
from typing import cast

from toktok.core import obligations as machine
from toktok.core import reminders as rules
from toktok.db.models import Obligation
from toktok.modules.reminders.schemas import ReminderStatus, ReminderType

#: What `source_kind` a row created through this surface carries.
#:
#: The facade selects on it, which is the whole reason it exists: without it
#: `/v1/reminders` would have to show every obligation in the table —
#: including work somebody else assigned — or guess from the absence of an
#: assigner, which is also true of a promise made to oneself in a meeting.
SOURCE = "reminder"

#: The reminder type a row reports when nobody chose one.
#:
#: Only reachable for rows that did not come through this surface, which is
#: every obligation written before it existed. `personal` is the honest
#: answer for the ones this surface creates and the least wrong for the rest.
DEFAULT_TYPE: ReminderType = "personal"

#: States that mean the work happened.
DONE = machine.DONE

#: States that mean somebody called it off, or it was refused, or it moved
#: to somebody else. All of them are "this is not going to happen, and not
#: because it was done".
CALLED_OFF: frozenset[str] = frozenset({"cancelled", "declined", "dismissed", "reassigned"})


def status_of(obligation: Obligation) -> ReminderStatus:
    """One of the reminder surface's four words for where this has got to.

    Order matters. A held row reports `paused` whatever state it is in,
    because that is the thing a person needs to know about it — the hold is
    why it has gone quiet, and the underlying state is why it will still be
    there when they start it again.
    """
    if obligation.paused_at is not None:
        return "paused"
    if obligation.state in DONE:
        return "completed"
    if obligation.state in CALLED_OFF:
        return "cancelled"
    # Everything else, including the two endings that stay visible. See the
    # module docstring: `pending` is the only one of the four that is not a
    # claim about something that did not happen.
    return "pending"


def type_of(obligation: Obligation) -> ReminderType:
    """The client's category for this row.

    Stored when it came through this surface, and otherwise derived from the
    structure, which carries the same information for the two cases a client
    filters on: a question nobody has answered is what `reply_required`
    means, and work somebody else asked for is a `task`.
    """
    stored = obligation.reminder_type
    if stored is not None and stored in ReminderType.__args__:  # type: ignore[attr-defined]
        return cast(ReminderType, stored)
    if obligation.kind == "question":
        return "reply_required"
    if obligation.assigner_id and obligation.assigner_id != obligation.owner_id:
        return "task"
    return DEFAULT_TYPE


def manner_of(obligation: Obligation) -> str:
    """Typed or spoken.

    Derived for rows that did not come through this surface, because for
    those it is genuinely known: a meeting recording is speech and a chat
    message is typing. Only the stored value is a statement by whoever
    created the row.
    """
    if obligation.source in ("text", "voice"):
        return obligation.source
    return "voice" if obligation.source_kind == "recording" else "text"


def rule_of(obligation: Obligation) -> rules.Recurrence | None:
    """The repeat rule on this row, or None.

    Checked against the three literals rather than for truthiness: a `freq`
    this code no longer understands must read as "does not repeat" instead
    of being handed to the occurrence walker.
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


#: What `due_at` says for a row with no deadline.
#:
#: `ReminderOut.due_at` is not optional and cannot become optional without
#: breaking every client that reads it, so a task waiting on a doorway
#: rather than a clock needs an instant to report. Far enough ahead that no
#: list, bucket or sort treats it as imminent, and the same trick the
#: reminders table used for its own place reminders before item 6 moved them
#: here — those rows carried a far-future `due_at` for exactly this reason.
#:
#: Nothing fires on it: a place-triggered row is fired by a crossing, and
#: the time sweep only looks at `next_reminder_at`.
NO_DEADLINE = dt.datetime(2099, 12, 31, tzinfo=dt.UTC)


def due_at_of(obligation: Obligation) -> dt.datetime:
    return obligation.deadline_at or NO_DEADLINE


def snoozed(obligation: Obligation) -> bool:
    """Whether somebody has pushed this back.

    The obligation column is an instant that lapses, where the reminder one
    was a sticky record of the old due time. So this answers "is it snoozed
    now" rather than "has it ever been", which is the more useful of the two
    and the one the word actually means.
    """
    return obligation.snoozed_until is not None

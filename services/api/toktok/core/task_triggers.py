"""When a confirmed task should start chasing.

Three triggers, and the whole module exists to keep them from becoming three
unrelated pieces of code. A task fires on arriving somewhere, on leaving
somewhere, or at a time — and whichever it is, what happens next is identical:
the obligation moves to `nagging` and the loop in `core/obligations.py` takes
over.

Pure, and on the server, for two different reasons that happen to agree.

The time trigger has to be evaluated server-side: the sweep is the only thing
that runs when the phone is asleep. The place triggers have to be evaluated
*off* the server — Android's own geofencing does it, registered by
`place-fences.ts`, because coordinates are not sent anywhere unless the
person shares them, and a server that decided arrivals
would need a stream of positions to decide from. So the phone reports a
crossing it has already detected, and this module decides whether that
crossing means anything for this task.

That split is why `fires` takes a crossing rather than a position. Nothing
here sees a coordinate.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Literal

#: What makes a task start chasing.
#:
#: `none` is a real value and the common one: most tasks are a line in a list
#: with no trigger at all, and giving them a trigger they did not ask for
#: would mean a notification nobody expected.
Trigger = Literal["none", "arrive", "leave", "time"]

TRIGGERS: frozenset[Trigger] = frozenset(Trigger.__args__)  # type: ignore[attr-defined]

DEFAULT_TRIGGER: Trigger = "none"

#: The two triggers that need somewhere to happen.
PLACE_TRIGGERS: frozenset[Trigger] = frozenset({"arrive", "leave"})


def trigger_of(raw: object) -> Trigger:
    """Whatever was stored, as something this module knows.

    Unrecognised becomes `none`. A trigger that cannot be understood must not
    be guessed at: firing on the wrong edge is a reminder to bring the tiffin
    delivered on the way *out* of the house.
    """
    if isinstance(raw, str) and raw in TRIGGERS:
        return raw
    return DEFAULT_TRIGGER


def needs_place(trigger: Trigger) -> bool:
    """Whether this trigger is meaningless without a place attached."""
    return trigger in PLACE_TRIGGERS


def needs_deadline(trigger: Trigger) -> bool:
    """Whether this trigger is meaningless without a time to fire at.

    The same argument as `needs_place`, for the other trigger. "Remind me at
    the deadline" on a task with no deadline is a reminder that can never
    fire, and accepting it quietly is the failure this feature keeps having:
    the person is told it is set, and nothing ever happens.
    """
    return trigger == "time"


def trigger_from_client(raw: object) -> Trigger | None:
    """A trigger a client sent, or `None` if it is not one we know.

    Separate from `trigger_of`, and the difference is the whole point.

    `trigger_of` reads *stored* data and coerces anything unrecognised to
    `none`, which is the right robustness for a column: a row written by an
    older version must not break a list.

    Input is the opposite case. Coercing an unknown trigger to `none` tells
    somebody their reminder is set and then never fires it — so this returns
    `None` and the caller answers with a sentence. Silence is the one failure
    mode this whole feature cannot afford.
    """
    # mypy narrows this itself: `raw in TRIGGERS` on a `frozenset[Trigger]`
    # is enough for it to know what `raw` is, so a cast here is redundant.
    if isinstance(raw, str) and raw in TRIGGERS:
        return raw
    return None


#: What the phone reports having detected. `place-fence-task.ts` produces
#: these, from the events Android's geofencing delivers.
Crossing = Literal["arrive", "leave"]


@dataclass(frozen=True, slots=True)
class Task:
    """The parts of an obligation a trigger decision depends on, and no more.

    A dataclass rather than the ORM row, so this is testable without a
    database and so the set of things that can influence the decision is
    visible in one place. Adding a field here is a deliberate act.
    """

    trigger: Trigger
    #: Null for a time or untriggered task.
    place_id: str | None
    #: When a `time` task starts chasing.
    #:
    #: The same column as the task's due date, and named the same as it on
    #: purpose. "Remind me at six" is one instant, and a second field for it
    #: would be a second chance for the two to disagree.
    deadline_at: dt.datetime | None
    #: While this is in the future the task is asleep, whatever else is true.
    snoozed_until: dt.datetime | None
    #: Only a task somebody has confirmed can fire. Suggestions never do.
    confirmed: bool


def fires_on_crossing(task: Task, *, crossing: Crossing, place_id: str, now: dt.datetime) -> bool:
    """Whether this place crossing should start chasing this task.

    Four things have to agree, and each of them is a way this went wrong in
    an earlier design:

    - the task was confirmed, because a suggestion that nags is the thing the
      gate exists to prevent;
    - it is not snoozed, because a snooze that a geofence can override is not
      a snooze;
    - the place matches, because a reminder tied to the office must not fire
      at the chemist;
    - the edge matches, because `arrive` and `leave` are opposite halves of
      the same fence and a task wants exactly one of them.
    """
    if not task.confirmed:
        return False
    if is_snoozed(task, now=now):
        return False
    if task.place_id is None or task.place_id != place_id:
        return False
    return task.trigger == crossing


def fires_on_time(task: Task, *, now: dt.datetime) -> bool:
    """Whether the clock says this task should start chasing.

    Only for `time` tasks. A place task with a deadline is still chased by the
    deadline machinery in `core/obligations.py` — that is a different thing
    from the trigger, and conflating them would mean a task tied to the office
    starts nagging at its deadline while the person is nowhere near it.
    """
    if not task.confirmed or task.trigger != "time":
        return False
    if is_snoozed(task, now=now):
        return False
    return task.deadline_at is not None and task.deadline_at <= now


def is_snoozed(task: Task, *, now: dt.datetime) -> bool:
    """Whether this task is asleep right now.

    Checked by both triggers rather than by the caller, because a snooze that
    one path honours and the other ignores is a snooze that works until the
    person walks through a door.
    """
    return task.snoozed_until is not None and task.snoozed_until > now


def is_ready_to_confirm(task: Task) -> bool:
    """Whether a suggestion has enough on it to be worth acting on.

    A place trigger with no place cannot fire, and offering it as though it
    could would be offering a reminder that silently never arrives. The UI
    uses this to decide whether to ask for a place before accepting the
    confirmation.
    """
    if needs_place(task.trigger) and task.place_id is None:
        return False
    return not (task.trigger == "time" and task.deadline_at is None)

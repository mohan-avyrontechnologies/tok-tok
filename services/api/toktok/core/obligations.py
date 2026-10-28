"""What an obligation is, and when it may become something else.

The state machine, the reminder schedules, and nothing else. No database, no
model, no clock of its own — every function here takes the time it should use
as an argument. That is what lets the whole lifecycle be tested without a
worker, a vendor, or waiting an hour for a nudge.

## Why one table's worth of states rather than three tables

`reply_watches` and three reminder *types* are three views of one thing. A
task A gives B passes through "waiting for an answer", "promised", and
"overdue" — the same obligation, three times. Today those are a watch and two
reminders with no column joining them, which is exactly why "B accepted the
thing A assigned" cannot be written down.

## The two states people ask about

`ACCEPTED` and `PROMISED` are not the same reply.

    "Ok, will do"            -> ACCEPTED   deadline inherited from the ask
    "Yes, I'll do it by 11"  -> PROMISED   deadline stated by the owner

A reply carrying both — which is what Example 1's "Yes, I will do that task by
tomorrow at 11 AM" is — passes through `ACCEPTED` and lands on `PROMISED` in
one transaction. Both are written to the event log, because "when did B agree"
and "when did B put a time on it" are different questions and somebody will
ask the first one.

`DUE_SOON` is derived from the deadline and stored anyway: entering it is what
*schedules* the reminders, and a state the UI can filter beats a date
comparison repeated on every render.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, replace
from typing import Literal

# --- states ---------------------------------------------------------------

State = Literal[
    # Found, and not acted on until a person says so. The agent suggests;
    # only a confirmation makes something that can nag.
    #
    # Neither live nor terminal, which is a third category this machine did
    # not have. A suggestion must never schedule a reminder — that is the
    # whole point of the gate — and must never look finished either, because
    # somebody has to decide about it.
    "suggested",
    "waiting_for_response",
    "accepted",
    "promised",
    "due_soon",
    "completed",
    "overdue",
    "abandoned",
    "declined",
    "unacknowledged",
    "cancelled",
    "reassigned",
    # The trigger fired and the task is being chased, repeatedly, until it is
    # done or silenced. Its own state because it is the only one with a
    # repeating cadence rather than a schedule of a few fixed touches.
    "nagging",
    # Explicitly not a commitment. Distinct from `completed` and from
    # `cancelled`: nothing was done, and nothing was called off — the agent
    # was wrong to suggest it. Kept as its own ending so "dismiss" can never
    # be counted as "done", which is a thing a person would notice in their
    # own list of what they finished.
    "dismissed",
]

#: Every state, for turning a stored string back into one.
STATES: frozenset[State] = frozenset(State.__args__)  # type: ignore[attr-defined]

#: States a thing can still move out of on its own. Everything else is an
#: ending, and an ending must not quietly acquire new reminders.
LIVE: frozenset[State] = frozenset(
    {"waiting_for_response", "accepted", "promised", "due_soon", "overdue", "nagging"}
)

#: Waiting on a person, not on a clock.
#:
#: Its own set rather than a member of `LIVE`, because every caller that asks
#: "should this be swept" means `LIVE` — and a suggestion swept would be a
#: suggestion that nags before anybody agreed to it, which is the one
#: behaviour the confirmation gate exists to prevent.
PROPOSED: frozenset[State] = frozenset({"suggested"})

#: Endings. `abandoned` and `unacknowledged` are endings that stay *visible* —
#: they stop nagging without pretending the work went away.
TERMINAL: frozenset[State] = frozenset(
    {
        "completed",
        "abandoned",
        "declined",
        "unacknowledged",
        "cancelled",
        "reassigned",
        "dismissed",
    }
)

#: The endings that mean the work happened. Deliberately one element.
#:
#: Exists so that "how many did I finish" cannot be answered by counting
#: everything terminal, which would count the suggestions somebody threw away.
DONE: frozenset[State] = frozenset({"completed"})

Event = Literal[
    # The confirmation gate.
    "confirmed",
    "dismissed",
    # The nag loop.
    "triggered",
    "snoozed",
    "assigned",
    "self_promised",
    "accepted",
    "promised",
    "declined",
    "completed",
    # Chasing something that had been given up on. The two endings that stay
    # visible are not decisions, so they can be undone — see `GIVEN_UP`.
    "revived",
    # One occurrence of a repeat is done, and the thing itself is not.
    #
    # Its own event rather than `completed` with a special case, because
    # `completed` is in `TERMINAL` and must stay there: `DONE` is how "how
    # many did I finish" is counted, and a repeating task that landed in it
    # every Monday would both end the series and be counted as finished
    # fifty-two times.
    #
    # So this is the one move that *leaves* a live state and comes back to
    # one. The row keeps its history, its place and its trigger; only
    # `deadline_at` advances to the next occurrence.
    "occurrence_completed",
    "cancelled",
    "reassigned",
    "nudge_cap_reached",
    "deadline_approaching",
    "deadline_passed",
    "overdue_cap_reached",
]

#: (from, event) -> to. Anything absent is refused, which is the point: a new
#: event cannot quietly invent a path through the machine.
TRANSITIONS: dict[tuple[State, Event], State] = {
    # Out of the suggestion gate.
    #
    # A confirmation lands in `accepted` rather than straight into `nagging`:
    # confirming is agreeing to do the thing, not asking to be chased this
    # second. The chasing starts when the trigger fires.
    ("suggested", "confirmed"): "accepted",
    ("suggested", "dismissed"): "dismissed",
    # The two answers to "From Sharath's recording: send the deck".
    #
    # `suggested` is what a task heard about *somebody else* is born in — see
    # `ObligationService.create`. It schedules nothing, so the person it
    # landed on is not chased until they answer, and these are how they
    # answer: Accept, or "Not mine".
    #
    # `accepted` rather than reusing `confirmed` because the endpoints differ
    # in who may call them, and that difference is the whole point here.
    # `confirm` admits either party on its own path; `accept` and `decline`
    # go through `_owned_by`, so an assignment cannot be agreed to by the
    # person who created it.
    #
    # "Not mine" is `declined` and not `dismissed`, because the two say
    # different things to the person waiting: dismissed is "the agent
    # misheard", declined is "I heard it and I am not doing it". Collapsing
    # them would lose the only fact the assigner needs.
    ("suggested", "accepted"): "accepted",
    ("suggested", "declined"): "declined",
    # Undoing a task nobody was asked about.
    #
    # `dismissed` and not `cancelled`, because those answer different
    # questions and the difference is the point of having both: cancelled is
    # work called off, dismissed is work that was never agreed to. A task
    # created automatically out of a mis-heard sentence belongs in the second
    # category however live its state was.
    #
    # Reachable only through `ObligationService.undo`, which refuses any row
    # a person made themselves or has already dealt with — see
    # `core/autonomy.py::can_undo`. Without that guard these two entries
    # would let anybody mark a real commitment "the agent got it wrong",
    # which is exactly the distinction they exist to keep.
    ("accepted", "dismissed"): "dismissed",
    ("promised", "dismissed"): "dismissed",
    # Finishing something that was only ever a suggestion. Somebody who does
    # the thing and then taps Done should not have to confirm it first.
    ("suggested", "completed"): "completed",
    ("waiting_for_response", "accepted"): "accepted",
    ("waiting_for_response", "promised"): "promised",
    ("waiting_for_response", "declined"): "declined",
    ("waiting_for_response", "nudge_cap_reached"): "unacknowledged",
    # Somebody can finish a task without ever answering the message that asked
    # for it, and that is a completion rather than an anomaly.
    ("waiting_for_response", "completed"): "completed",
    ("accepted", "promised"): "promised",
    ("accepted", "deadline_approaching"): "due_soon",
    ("accepted", "completed"): "completed",
    ("accepted", "deadline_passed"): "overdue",
    ("promised", "deadline_approaching"): "due_soon",
    ("promised", "completed"): "completed",
    ("promised", "deadline_passed"): "overdue",
    ("due_soon", "completed"): "completed",
    ("due_soon", "deadline_passed"): "overdue",
    ("overdue", "completed"): "completed",
    ("overdue", "overdue_cap_reached"): "abandoned",
    # The trigger firing, from any state that is still waiting to be done.
    # `nagging` is reachable from itself so a second trigger — leaving the
    # office twice in an evening — restarts the cadence rather than being
    # refused.
    ("accepted", "triggered"): "nagging",
    ("promised", "triggered"): "nagging",
    ("due_soon", "triggered"): "nagging",
    ("overdue", "triggered"): "nagging",
    ("nagging", "triggered"): "nagging",
    # And the two ways out of it. Snoozing returns it to `accepted`, which is
    # what stops the cadence without pretending the task is finished: the
    # trigger can fire again, and the deadline machinery still applies.
    ("nagging", "completed"): "completed",
    ("nagging", "snoozed"): "accepted",
    ("nagging", "deadline_passed"): "overdue",
}

# Cancellation and reassignment are reachable from every live state, so they
# are added here rather than written out eleven times above.
for _live in LIVE:
    TRANSITIONS[(_live, "cancelled")] = "cancelled"
    TRANSITIONS[(_live, "reassigned")] = "reassigned"

# And from `suggested`, which is not live and needs both for the same reasons.
#
# A task waiting on somebody else's Accept is exactly the one most likely to
# be called off or sent to the right person: "never mind, I will do it" and
# "that was Chandra, not Bhavna" are the two things anybody says about a row
# they have just watched land on the wrong list.
#
# `snoozed` is deliberately not here. Snoozing is how somebody quiets a task
# that is chasing them, and this state chases nobody — offering it would be a
# button that silences silence. The honest answers are Accept and "Not mine".
TRANSITIONS[("suggested", "cancelled")] = "cancelled"
TRANSITIONS[("suggested", "reassigned")] = "reassigned"

# Ticking off one occurrence of a repeat, from anywhere it could be ticked
# off. Lands in `accepted` — still agreed to, nothing scheduled yet for the
# next one until `schedule_for` is asked, which is exactly the state a fresh
# occurrence is in.
#
# Not added for `waiting_for_response`: that state is waiting on a person to
# answer, and an answer is not an occurrence. A repeat assigned to somebody
# else who has not replied yet has nothing to tick off.
for _live in LIVE - {"waiting_for_response"}:
    TRANSITIONS[(_live, "occurrence_completed")] = "accepted"

#: Endings that stay visible, and can therefore be acted on again.
#:
#: `abandoned` and `unacknowledged` are the two endings that do not claim
#: anything was decided — the chasing stopped, the work did not go away. So a
#: person looking at one and saying "actually, I did that" or "chase me about
#: this again" is making a sensible request, and there has to be a move for
#: it.
#:
#: This matters most through `/v1/reminders`, whose four statuses have no word
#: for "given up on": such a row reports as `pending`, so a client may act on
#: it, and acting has to work. See `modules/reminders/as_obligations`.
GIVEN_UP: frozenset[State] = frozenset({"abandoned", "unacknowledged"})

for _given_up in GIVEN_UP:
    # Back to the state a thing is in when it is agreed to and not yet
    # scheduled, which is what a revived task is. The deadline machinery
    # then applies again from wherever it stands.
    TRANSITIONS[(_given_up, "revived")] = "accepted"
    # And done is done, whenever somebody says so. "I gave up chasing you
    # and you did it anyway" is a completion, not an anomaly.
    TRANSITIONS[(_given_up, "completed")] = "completed"


class IllegalTransitionError(Exception):
    """An event that has no path from the state it was applied to.

    Raised rather than ignored. A model that decides a completed task has just
    been accepted is telling us something is wrong, and swallowing it would
    turn a visible bug into a slow drift in the data.
    """

    def __init__(self, state: State, event: Event) -> None:
        super().__init__(f"{event!r} is not a move from {state!r}")
        self.state = state
        self.event = event


def next_state(state: State, event: Event) -> State:
    """Where this event leads, or an error if it leads nowhere."""
    try:
        return TRANSITIONS[(state, event)]
    except KeyError:
        raise IllegalTransitionError(state, event) from None


def can(state: State, event: Event) -> bool:
    """Whether the move is legal, without raising."""
    return (state, event) in TRANSITIONS


def is_live(state: State) -> bool:
    return state in LIVE


def state_of(raw: str) -> State:
    """The column's string as a state, checked rather than asserted.

    A `Mapped[str]` has to become a `State` somewhere, and doing it here means
    one place that fails loudly on a value the machine does not know — rather
    than a `cast` at every call site, which tells the type checker to stop
    looking and tells a reader nothing.
    """
    if raw not in STATES:
        raise ValueError(f"not a state: {raw!r}")
    # No cast needed: `in STATES` is enough for the type checker to narrow it.
    return raw


# --- reminder policy ------------------------------------------------------


#: How long an open task stays quiet before it starts asking.
#:
#: A task with no time on it and no place attached used to say nothing, ever.
#: That is the one failure mode a reminder product cannot have: "call the
#: bank" with no "when" is still a thing somebody wanted to be reminded of,
#: and silence is the product quietly deciding it was not.
#:
#: Four settings rather than a number, because the useful answers are a short
#: list and a minutes field invites somebody to type 2 and then turn the whole
#: feature off.
#:
#: `None` is "only when I ask" — the old behaviour, kept as a choice because
#: somebody who works from the list rather than from notifications should be
#: able to say so, and because an assistant with no off switch gets muted
#: wholesale.
DELAY_CHOICES: dict[str, dt.timedelta | None] = {
    "immediately": dt.timedelta(0),
    "after_1h": dt.timedelta(hours=1),
    "after_4h": dt.timedelta(hours=4),
    "when_i_ask": None,
}

#: Kept as the old name so the migration, the tests and the client that read
#: it keep working. One vocabulary, two settings with different defaults —
#: how long an open task stays quiet, and how long somebody gets to answer a
#: question before both parties hear about it.
OPEN_TASK_CHOICES = DELAY_CHOICES

#: The default, and it is not "immediately".
#:
#: A meeting produces four action items in one go. Immediately means four
#: notifications while people are still standing up from the table, about work
#: they have just finished discussing — which is the fastest way to make
#: somebody turn tasks off altogether. An hour later they are at a desk and
#: the list is useful.
#:
#: "Immediately" is still offered, because for a task typed by hand it is
#: exactly right: somebody who writes "call the bank" and means now should
#: not wait an hour to hear about it.
DEFAULT_OPEN_TASKS = "after_1h"

#: How long somebody gets to answer before the asking starts.
#:
#: Four hours, which is longer than the open-task hour and deliberately so.
#: An open task is a note to yourself and an hour of quiet is politeness. An
#: unanswered question is somebody *else* being chased, and four hours is
#: about the span in which a normal conversation answers itself — most
#: questions never need a reminder at all, and the ones nudged at twenty
#: minutes were nudged about a message the person had not finished reading.
DEFAULT_REPLY_WAIT = "after_4h"


def reply_wait_delay(choice: str | None) -> dt.timedelta | None:
    """How long to wait for a reply, or the default for anything unknown.

    Coerced rather than refused, like `open_task_delay`, and falling back the
    same way: to a delay rather than to silence. An unreadable value must not
    be the reason nobody was ever chased.
    """
    if choice in DELAY_CHOICES:
        return DELAY_CHOICES[choice]
    return DELAY_CHOICES[DEFAULT_REPLY_WAIT]


def open_task_delay(choice: str | None) -> dt.timedelta | None:
    """The chosen delay, or the default for anything unrecognised.

    Coerced rather than refused, like `importance_of`: this arrives from a
    column that an older deploy may not have written and from a client that
    may be a version ahead. Falling back to the default keeps an open task
    audible, which is the failure direction that matters — the alternative
    reading of an unknown value is silence, and silence is the bug.
    """
    if choice in DELAY_CHOICES:
        return DELAY_CHOICES[choice]
    return DELAY_CHOICES[DEFAULT_OPEN_TASKS]


@dataclass(frozen=True, slots=True)
class Policy:
    """Every interval in one object, so they can be tuned without a deploy.

    Defaults are the ones agreed with the product owner. They are deliberately
    bounded: an assistant that can nag indefinitely gets muted, and a muted
    assistant reminds nobody of anything.
    """

    # Waiting for an answer. First nudge is not immediate: most questions are
    # answered within minutes and should never produce a reminder at all.
    #
    # Four hours rather than twenty minutes, and then every fifteen until it
    # is answered or called off. The old shape — 20m, then 30m, four times,
    # then one escalation and silence — was wrong at both ends. Twenty
    # minutes chases somebody about a message they may not have finished
    # reading; stopping after four means the thing everybody has forgotten
    # about is the thing nothing mentions again.
    #
    # `first_nudge` is this person's own setting. See `DELAY_CHOICES`, and
    # `None` for "only when I ask".
    first_nudge: dt.timedelta | None = dt.timedelta(hours=4)
    nudge_interval: dt.timedelta = dt.timedelta(minutes=15)
    # No cap. Uncapped is the product decision rather than a missing number:
    # a question that stops being asked about is a question that quietly
    # stopped mattering, which is the opposite of what tracking it was for.
    #
    # Kept as a field so a deployment can put a ceiling back, and the
    # escalation path below stays reachable when one is set.
    max_nudges: int | None = None

    # Before a deadline, to the person who owes the work. Three touches at
    # widening distance, matching how people actually plan.
    lead_times: tuple[dt.timedelta, ...] = (
        dt.timedelta(hours=24),
        dt.timedelta(hours=2),
        dt.timedelta(minutes=15),
    )
    # Under this, a deadline is too close to split into several reminders. One
    # is more useful than three inside ten minutes.
    min_split: dt.timedelta = dt.timedelta(minutes=20)

    # The assigner hears once, two hours out. More than that makes Tok-Tok a
    # nag about somebody else's work.
    assigner_lead: dt.timedelta = dt.timedelta(hours=2)

    # After a deadline. Three widening touches, and then the ordinary chase
    # rather than silence.
    #
    # It used to stop after the third, on the reasoning that an overdue task
    # ignored three times is a conversation to have rather than a
    # notification to repeat. That is true of a task somebody else assigned
    # and chased — and false of the common case, which is work the person
    # still intends to do and has lost track of. The product went quiet at
    # exactly the moment it was most needed, and the task sat in a list
    # nobody reads.
    #
    # So the steps are the shape of the first day — fifteen minutes, two
    # hours, a day — and after that it falls through to `nag_interval`, the
    # same fifteen minutes everything else is chased on, until it is done or
    # snoozed. `max_overdue_nudges` is kept so a deployment can put the
    # silence back.
    overdue_steps: tuple[dt.timedelta, ...] = (
        dt.timedelta(minutes=15),
        dt.timedelta(hours=2),
        dt.timedelta(days=1),
    )
    max_overdue_nudges: int | None = None

    # Local hours in which nothing is delivered. Deferred, never dropped — a
    # missed deadline still exists at eight in the morning.
    quiet_start_hour: int = 21
    quiet_end_hour: int = 8

    # When a deadline counts as near, which is what moves a row to `due_soon`.
    due_soon_within: dt.timedelta = dt.timedelta(hours=24)

    # How long a task with no time and no place waits before it starts
    # asking. `None` is "only when I ask". See `OPEN_TASK_CHOICES`.
    #
    # The one interval in this object that *is* a user setting, and the
    # exception is deliberate: everything else here is how insistently the
    # product chases, which is its own judgement. This is whether it chases
    # at all, which is the person's.
    open_task_after: dt.timedelta | None = dt.timedelta(hours=1)

    # --- the nag loop -----------------------------------------------------
    #
    # Once a trigger fires, the task is chased on a repeating interval rather
    # than on a schedule of fixed touches. Two intervals, by importance.
    nag_interval: dt.timedelta = dt.timedelta(minutes=15)
    urgent_nag_interval: dt.timedelta = dt.timedelta(minutes=5)

    # How long a snooze buys. Twice the nag interval, so snoozing is
    # meaningfully longer than waiting and still shorter than forgetting.
    snooze_multiplier: int = 2

    # A cap on the repeating nag, or `None` for "until it is done".
    #
    # `None` is what was asked for and what is shipped. It is also the setting
    # with the sharpest edge in this file: a reminder that cannot be silenced
    # except by finishing the task is the behaviour people want from a
    # medication alarm and the behaviour that gets an app uninstalled when it
    # is wrong about the task. Snoozing is the relief valve, which is why
    # snoozing is reachable from `nagging` for every importance including
    # medical.
    max_nags: int | None = None


DEFAULT_POLICY = Policy()

# --- importance -----------------------------------------------------------

#: How much a task is allowed to insist.
#:
#: Three values and not a number, because the only thing this controls is a
#: choice between two intervals and whether quiet hours apply — and a float
#: would invite a fourth meaning nobody defined.
Importance = Literal["normal", "important", "medical"]

IMPORTANCES: frozenset[Importance] = frozenset(Importance.__args__)  # type: ignore[attr-defined]

DEFAULT_IMPORTANCE: Importance = "normal"


def importance_of(raw: object) -> Importance:
    """Whatever was stored or extracted, as something this module knows.

    Anything unrecognised becomes `normal`. A model inventing "urgent" must
    not produce a task that nags every five minutes and bypasses the night —
    the quiet default is the safe direction for a value that arrives from a
    language model.
    """
    if isinstance(raw, str) and raw in IMPORTANCES:
        return raw
    return DEFAULT_IMPORTANCE


def nag_interval_for(importance: Importance, policy: Policy = DEFAULT_POLICY) -> dt.timedelta:
    """How long between nags for a task of this importance."""
    if importance in ("important", "medical"):
        return policy.urgent_nag_interval
    return policy.nag_interval


def snooze_until(
    moment: dt.datetime, importance: Importance, policy: Policy = DEFAULT_POLICY
) -> dt.datetime:
    """When a snoozed task starts chasing again."""
    return moment + nag_interval_for(importance, policy) * policy.snooze_multiplier


def ignores_quiet_hours(importance: Importance) -> bool:
    """Whether the night applies to this task. It always does, now.

    This used to answer True for `medical`, on the argument that medication
    and safety are the category of thing that cannot wait until eight — a
    dose deferred to morning is the reminder failing at the one job it had.
    That argument is still true, and it was affordable only while nothing
    medical could be created without somebody being asked first.

    Nothing is asked about any more. A medical item is now created from a
    sentence in a recording like any other, so the loudest thing the product
    can do is also the thing it can now do by mistake: a 3 AM alarm about
    somebody else's tablets, from a misheard line, with nobody having agreed
    to it.

    So the exemption goes and the auto-creation comes in its place. A medical
    reminder that is wrong now waits until morning to be wrong, and one that
    is right is late rather than absent — which is the trade that makes
    creating it without asking survivable at all.

    Kept as a function rather than deleted at the call sites: it is a product
    decision with an argument on both sides, and one place to change it back
    is worth more than four `if` statements removed.
    """
    return False


def next_nag_at(
    *,
    last_nag_at: dt.datetime,
    count: int,
    importance: Importance,
    policy: Policy = DEFAULT_POLICY,
) -> dt.datetime | None:
    """When to chase again, or `None` when the cap says stop.

    Measured from the last nag rather than from the trigger, so a phone that
    was off for an hour resumes the cadence instead of firing twelve times to
    catch up.
    """
    if policy.max_nags is not None and count >= policy.max_nags:
        return None
    return last_nag_at + nag_interval_for(importance, policy)


def policy_for(
    *,
    quiet_hours_enabled: bool,
    quiet_start_hour: int,
    quiet_end_hour: int,
    open_tasks: str | None = None,
    reply_wait: str | None = None,
    base: Policy = DEFAULT_POLICY,
) -> Policy:
    """`base`, with this person's own two settings in place of the defaults.

    Stays here, and stays pure, because `core/` is what makes the policy
    testable without a database — the caller reads three columns off a user row
    and hands them over. Nothing in this module knows what a user is.

    Switching quiet hours off is expressed as a window of zero length rather
    than a fourth field. `is_quiet` compares `start <= hour < end` when the
    window does not cross midnight, so an equal pair is never quiet for any
    hour — which means every caller already handles "disabled" without a
    branch, and there is no second way to spell it that could disagree with
    the first.
    """
    chosen = replace(
        base,
        open_task_after=open_task_delay(open_tasks),
        # The asker's patience, as the first nudge. See `Policy.first_nudge`.
        first_nudge=reply_wait_delay(reply_wait),
    )
    if not quiet_hours_enabled:
        return replace(chosen, quiet_start_hour=0, quiet_end_hour=0)
    return replace(chosen, quiet_start_hour=quiet_start_hour, quiet_end_hour=quiet_end_hour)


def next_nudge_at(
    *,
    created_at: dt.datetime,
    count: int,
    policy: Policy = DEFAULT_POLICY,
    last_nudge_at: dt.datetime | None = None,
) -> dt.datetime | None:
    """When the next waiting-for-response nudge is due, or `None` for never.

    Two shapes, and which one applies is the count. The first is a wait: the
    person gets `first_nudge` — four hours by default, their own setting — to
    answer before anybody is told anything. After that it is a repeating
    interval, every fifteen minutes, until the question is answered or
    called off.

    `None` means no more: either the asking is switched off for this person
    (`first_nudge` is None, "only when I ask"), or a deployment has set
    `max_nudges` and it has been reached — which the caller turns into
    `nudge_cap_reached`, one escalation and then silence. With no cap, which
    is the default, that branch is unreachable.

    Measured from `last_nudge_at` once the repeating has started, not from
    `created_at` plus a multiple. A question asked three days ago and nudged
    a minute ago is due in fifteen minutes, not three days overdue — and the
    arithmetic version got that wrong for any row the sweep had missed a
    pass on.
    """
    if policy.first_nudge is None:
        return None
    if policy.max_nudges is not None and count >= policy.max_nudges:
        return None
    if count == 0:
        return created_at + policy.first_nudge
    return (last_nudge_at or created_at) + policy.nudge_interval


def deadline_reminders(
    *,
    deadline_at: dt.datetime,
    now: dt.datetime,
    policy: Policy = DEFAULT_POLICY,
) -> list[dt.datetime]:
    """When to remind the owner before a deadline.

    Lead times already in the past are dropped rather than fired immediately —
    a reminder that something is due in 24 hours, sent an hour before it is
    due, is worse than no reminder.

    Inside `min_split` there is one reminder, at the deadline itself. Three
    reminders in the last ten minutes is noise wearing the shape of help.
    """
    remaining = deadline_at - now
    if remaining <= dt.timedelta(0):
        return []
    if remaining < policy.min_split:
        return [deadline_at]
    return [deadline_at - lead for lead in policy.lead_times if deadline_at - lead > now]


def next_overdue_at(
    *,
    deadline_at: dt.datetime,
    count: int,
    policy: Policy = DEFAULT_POLICY,
    last_nudge_at: dt.datetime | None = None,
) -> dt.datetime | None:
    """When to nudge about something already late, or `None` when spent.

    Three widening touches measured from the deadline — fifteen minutes, two
    hours, a day — and then the ordinary chase interval, measured from the
    last nudge, for as long as it stays undone.

    `None` only when a deployment has set `max_overdue_nudges`. By default
    there is no cap: going quiet about something late is the product giving
    up on the one thing it was asked to hold on to.
    """
    if policy.max_overdue_nudges is not None and count >= policy.max_overdue_nudges:
        return None
    if count < len(policy.overdue_steps):
        return deadline_at + policy.overdue_steps[count]
    # Past the widening steps. From the last nudge rather than the deadline,
    # so a task a week late is due in fifteen minutes rather than a week ago.
    return (last_nudge_at or deadline_at) + policy.nag_interval


def is_quiet(moment: dt.datetime, policy: Policy = DEFAULT_POLICY) -> bool:
    """Whether `moment` falls in the hours when nothing is delivered.

    `moment` must already be in the person's own zone; this does not convert,
    because a quiet-hours rule applied in the wrong timezone is worse than
    none and the conversion belongs where the zone is known.

    The window crosses midnight, so the comparison is an `or` rather than the
    `and` that reads more naturally and is wrong.
    """
    hour = moment.hour
    if policy.quiet_start_hour > policy.quiet_end_hour:
        return hour >= policy.quiet_start_hour or hour < policy.quiet_end_hour
    return policy.quiet_start_hour <= hour < policy.quiet_end_hour


def defer_past_quiet(moment: dt.datetime, policy: Policy = DEFAULT_POLICY) -> dt.datetime:
    """Push a delivery to the end of quiet hours, keeping the date right.

    Never moves anything earlier, and never drops it. Something due at two in
    the morning is delivered at eight, not forgotten and not at two.
    """
    if not is_quiet(moment, policy):
        return moment
    candidate = moment.replace(hour=policy.quiet_end_hour, minute=0, second=0, microsecond=0)
    # Before the start of quiet hours means we are in the small hours of the
    # following day already, so the end of quiet hours is today's.
    if candidate <= moment and moment.hour >= policy.quiet_start_hour:
        candidate += dt.timedelta(days=1)
    return candidate


# --- the obligation, as a value ------------------------------------------


@dataclass(frozen=True, slots=True)
class Schedule:
    """What is owed to whom, and when. Pure; the row is written elsewhere."""

    state: State
    next_reminder_at: dt.datetime | None
    reminder_count: int
    escalate: bool = False


def schedule_for(
    *,
    state: State,
    created_at: dt.datetime,
    deadline_at: dt.datetime | None,
    reminder_count: int,
    now: dt.datetime,
    policy: Policy = DEFAULT_POLICY,
    # Only consulted in the `nagging` state. Defaulted so that every caller
    # written before the nag loop existed keeps working unchanged.
    importance: Importance = DEFAULT_IMPORTANCE,
    last_nag_at: dt.datetime | None = None,
    # Whether this task speaks *at* its deadline rather than before it.
    #
    # True for a `time` trigger, which is what "remind me at six" is. The
    # lead times below — a day, two hours, fifteen minutes — are for work
    # somebody owes, where "this is nearly due" is a useful thing to hear.
    # For a task whose deadline *is* the moment it speaks, hearing about it
    # beforehand is being told early about the thing you asked to be told
    # about later, which is one notification too many and reads as a bug.
    #
    # Defaulted false so every caller written before time triggers existed
    # keeps the behaviour it had.
    at_deadline: bool = False,
    # Whether a place is being watched for this task.
    #
    # The one thing that may keep a task with no deadline silent. A place
    # trigger *is* its reminder — "when I am near the chemist" — and starting
    # a timer alongside it would mean the task went off at a desk an hour
    # after it was created, about somewhere the person had not been.
    #
    # A time trigger needs no such flag: it has a deadline, so it never
    # reaches the branch this guards.
    watched_place: bool = False,
    # Whether the person who was asked has said anything back.
    #
    # Stops the chase without touching the state — see
    # `Obligation.answered_at`. A reply is not a verdict on the work, so
    # there is nothing for the machine to move.
    answered: bool = False,
) -> Schedule:
    """The next thing that should happen to this obligation, if anything.

    One function for every state, so there is one place to read the policy
    off rather than four scattered schedulers that drift apart.
    """
    if state not in LIVE:
        return Schedule(state=state, next_reminder_at=None, reminder_count=reminder_count)

    if state == "waiting_for_response":
        if answered:
            # They replied. Nothing more to ask about, and nobody to tell:
            # the asker finds out by reading the reply.
            return Schedule(state=state, next_reminder_at=None, reminder_count=reminder_count)
        due = next_nudge_at(
            created_at=created_at,
            count=reminder_count,
            policy=policy,
            # So a row the sweep missed a pass on is due fifteen minutes from
            # its last nudge rather than retroactively overdue.
            last_nudge_at=last_nag_at,
        )
        if due is None:
            # Cap reached: the assigner is told once and the nagging stops.
            return Schedule(
                state=state,
                next_reminder_at=None,
                reminder_count=reminder_count,
                escalate=True,
            )
        return Schedule(state=state, next_reminder_at=due, reminder_count=reminder_count)

    if state == "nagging":
        # A repeating interval, not a schedule of fixed touches — and checked
        # before the deadline branches below, which would otherwise claim this
        # state and reschedule a chase as a deadline reminder.
        #
        # `reminder_count` is the number of nags in *this* episode. The field
        # is per-phase by design — see `Obligation.reminder_count` — and the
        # trigger firing resets it, so a task snoozed in the morning and
        # re-triggered at night does not arrive already at its cap.
        due = next_nag_at(
            last_nag_at=last_nag_at or created_at,
            count=reminder_count,
            importance=importance,
            policy=policy,
        )
        return Schedule(
            state=state,
            next_reminder_at=due,
            reminder_count=reminder_count,
            # No escalation. Running out of nags is not a thing to tell
            # somebody else about: the person has been asked plenty of times
            # and the answer is to stop asking, not to report them.
            escalate=False,
        )

    if at_deadline and deadline_at is not None and state != "overdue":
        # The moment itself, or now if it has already gone by: late beats
        # lost, and a sweep that was down over the deadline should still
        # deliver rather than silently skip it.
        return Schedule(
            state=state,
            next_reminder_at=max(deadline_at, now) if deadline_at < now else deadline_at,
            reminder_count=reminder_count,
        )

    if state == "overdue" and deadline_at is not None:
        due = next_overdue_at(
            deadline_at=deadline_at,
            count=reminder_count,
            policy=policy,
            last_nudge_at=last_nag_at,
        )
        return Schedule(
            state=state,
            next_reminder_at=due,
            reminder_count=reminder_count,
            escalate=due is None,
        )

    # accepted / promised / due_soon, all of which are about a deadline.
    if deadline_at is None:
        # No time and no place, which used to mean silence for ever.
        #
        # The reasoning was that an agreement with no "by when" has nothing
        # to remind about, and inventing a deadline would be inventing a fact
        # about the work. That is right about the deadline and wrong about the
        # reminder: "call the bank" is a thing somebody asked to be reminded
        # of, and a product that says nothing has decided on their behalf
        # that they did not mean it.
        #
        # So the delay is not a guessed deadline. Nothing is written to
        # `deadline_at`, the task never goes "overdue", and it is never
        # described as due at a time nobody said — it simply starts asking,
        # and then keeps asking on the ordinary nag interval until it is done
        # or snoozed.
        if watched_place:
            # Its reminder is a doorway, not a clock.
            return Schedule(state=state, next_reminder_at=None, reminder_count=reminder_count)
        if policy.open_task_after is None:
            # "Only when I ask". The one way back to silence, chosen rather
            # than inherited.
            return Schedule(state=state, next_reminder_at=None, reminder_count=reminder_count)
        return Schedule(
            state=state,
            # From `created_at`, which every caller passes as the moment the
            # row reached this state — so accepting a task somebody else
            # raised starts its hour from the acceptance rather than from a
            # recording made yesterday.
            next_reminder_at=created_at + policy.open_task_after,
            reminder_count=reminder_count,
        )

    upcoming = [
        at for at in deadline_reminders(deadline_at=deadline_at, now=now, policy=policy) if at > now
    ]
    return Schedule(
        state=state,
        next_reminder_at=min(upcoming) if upcoming else None,
        reminder_count=reminder_count,
    )


def due_soon_at(deadline_at: dt.datetime, policy: Policy = DEFAULT_POLICY) -> dt.datetime:
    """When an accepted obligation becomes `due_soon`."""
    return deadline_at - policy.due_soon_within


def with_event(schedule: Schedule, event: Event) -> Schedule:
    """Apply an event to a schedule, moving its state.

    Thin on purpose — the real work is `next_state`, and this exists so the
    service never has to construct a `Schedule` by hand and get the reset of
    `reminder_count` wrong.
    """
    moved = next_state(schedule.state, event)
    # A new phase starts its own count. Carrying the waiting-for-response
    # count into the deadline reminders would silence them.
    return Schedule(state=moved, next_reminder_at=None, reminder_count=0)


__all__ = [
    "DEFAULT_POLICY",
    "LIVE",
    "TERMINAL",
    "TRANSITIONS",
    "Event",
    "IllegalTransitionError",
    "Policy",
    "Schedule",
    "State",
    "can",
    "deadline_reminders",
    "defer_past_quiet",
    "due_soon_at",
    "is_live",
    "is_quiet",
    "next_nudge_at",
    "next_overdue_at",
    "next_state",
    "policy_for",
    "replace",
    "schedule_for",
    "with_event",
]

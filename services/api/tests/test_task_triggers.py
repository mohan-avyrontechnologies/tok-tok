"""The confirmation gate, the trigger decisions, and the nag cadence.

Three things are pinned here, and each of them is a promise to a person
rather than an implementation detail.

**A suggestion never nags.** The agent extracts commitments from recordings
and chats, and it is wrong sometimes. An extraction that starts reminding
before anybody agreed to it is the failure that would make the feature
unusable, so "confirmed" is a precondition on every path that can fire.

**Dismiss is not done.** Throwing away a bad suggestion must never be counted
as finishing work. A person reading their own list of what they completed
would notice, and would be right to stop trusting it.

**A snooze holds.** Including against a geofence. A snooze that a doorway can
override is not a snooze.
"""

from __future__ import annotations

import datetime as dt
from typing import TypedDict

import pytest
from typing_extensions import Unpack

from toktok.core import obligations as machine
from toktok.core.task_triggers import (
    Task,
    Trigger,
    fires_on_crossing,
    fires_on_time,
    is_ready_to_confirm,
    needs_place,
    trigger_of,
)

NOW = dt.datetime(2026, 10, 16, 18, 30, tzinfo=dt.UTC)


class _Fields(TypedDict, total=False):
    """`Task`'s arguments, so `**` keeps their types.

    Spelled out rather than `dict[str, object]`, which is what this was: that
    erases every field to `object` and makes the splat below unanswerable —
    four errors on one line, each saying a different argument could be
    anything. It also silently allowed a misspelled override, which is the
    bug a helper like this is most likely to hide.
    """

    trigger: Trigger
    place_id: str | None
    deadline_at: dt.datetime | None
    snoozed_until: dt.datetime | None
    confirmed: bool


def task(**over: Unpack[_Fields]) -> Task:
    base: _Fields = {
        "trigger": "arrive",
        "place_id": "place-home",
        "deadline_at": None,
        "snoozed_until": None,
        "confirmed": True,
    }
    base.update(over)
    return Task(**base)


class TestTheConfirmationGate:
    def test_a_suggestion_is_neither_live_nor_finished(self) -> None:
        """The third category. Swept by nothing, hidden by nothing."""
        assert "suggested" not in machine.LIVE
        assert "suggested" not in machine.TERMINAL
        assert "suggested" in machine.PROPOSED

    def test_confirming_produces_something_that_can_be_chased(self) -> None:
        assert machine.next_state("suggested", "confirmed") == "accepted"
        assert machine.is_live("accepted")

    def test_confirming_does_not_start_chasing_immediately(self) -> None:
        """Agreeing to do a thing is not asking to be nagged this second."""
        assert machine.next_state("suggested", "confirmed") != "nagging"

    def test_dismissing_ends_it_without_completing_it(self) -> None:
        after = machine.next_state("suggested", "dismissed")
        assert after == "dismissed"
        assert after in machine.TERMINAL
        assert after not in machine.DONE

    def test_dismissed_is_not_counted_as_done(self) -> None:
        """The promise this file exists for, stated twice on purpose."""
        assert frozenset({"completed"}) == machine.DONE
        assert "dismissed" not in machine.DONE

    def test_a_suggestion_cannot_be_triggered(self) -> None:
        """No path from the gate to the nag loop that skips a person."""
        assert not machine.can("suggested", "triggered")
        with pytest.raises(machine.IllegalTransitionError):
            machine.next_state("suggested", "triggered")

    def test_a_suggestion_can_be_completed_directly(self) -> None:
        """Somebody who just does the thing should not have to confirm first."""
        assert machine.next_state("suggested", "completed") == "completed"


class TestPlaceTriggers:
    def test_arriving_at_the_right_place_fires(self) -> None:
        assert fires_on_crossing(task(), crossing="arrive", place_id="place-home", now=NOW)

    def test_leaving_does_not_fire_an_arrive_task(self) -> None:
        """Opposite halves of one fence. A task wants exactly one of them."""
        assert not fires_on_crossing(task(), crossing="leave", place_id="place-home", now=NOW)

    def test_the_wrong_place_does_not_fire(self) -> None:
        assert not fires_on_crossing(task(), crossing="arrive", place_id="place-office", now=NOW)

    def test_an_unconfirmed_suggestion_never_fires(self) -> None:
        assert not fires_on_crossing(
            task(confirmed=False), crossing="arrive", place_id="place-home", now=NOW
        )

    def test_a_snooze_survives_a_doorway(self) -> None:
        snoozed = task(snoozed_until=NOW + dt.timedelta(minutes=10))
        assert not fires_on_crossing(snoozed, crossing="arrive", place_id="place-home", now=NOW)

    def test_an_expired_snooze_fires_again(self) -> None:
        woken = task(snoozed_until=NOW - dt.timedelta(seconds=1))
        assert fires_on_crossing(woken, crossing="arrive", place_id="place-home", now=NOW)

    def test_a_task_with_no_place_cannot_fire(self) -> None:
        assert not fires_on_crossing(
            task(place_id=None), crossing="arrive", place_id="place-home", now=NOW
        )


class TestTimeTriggers:
    def test_a_due_time_fires(self) -> None:
        due = task(trigger="time", place_id=None, deadline_at=NOW - dt.timedelta(seconds=1))
        assert fires_on_time(due, now=NOW)

    def test_a_future_time_does_not(self) -> None:
        later = task(trigger="time", place_id=None, deadline_at=NOW + dt.timedelta(minutes=1))
        assert not fires_on_time(later, now=NOW)

    def test_a_place_task_is_not_fired_by_the_clock(self) -> None:
        """Its deadline is chased separately, and from somewhere else.

        Conflating the two would have a task tied to the office start nagging
        at its deadline while the person is at home.
        """
        placed = task(trigger="arrive", deadline_at=NOW - dt.timedelta(hours=1))
        assert not fires_on_time(placed, now=NOW)

    def test_an_unconfirmed_time_task_never_fires(self) -> None:
        unconfirmed = task(
            trigger="time", place_id=None, deadline_at=NOW - dt.timedelta(hours=1), confirmed=False
        )
        assert not fires_on_time(unconfirmed, now=NOW)

    def test_a_snooze_holds_against_the_clock_too(self) -> None:
        snoozed = task(
            trigger="time",
            place_id=None,
            deadline_at=NOW - dt.timedelta(hours=1),
            snoozed_until=NOW + dt.timedelta(minutes=5),
        )
        assert not fires_on_time(snoozed, now=NOW)


class TestWhatCanBeConfirmed:
    def test_a_place_trigger_needs_a_place(self) -> None:
        assert not is_ready_to_confirm(task(place_id=None))
        assert is_ready_to_confirm(task())

    def test_a_time_trigger_needs_a_time(self) -> None:
        assert not is_ready_to_confirm(task(trigger="time", place_id=None))
        assert is_ready_to_confirm(task(trigger="time", place_id=None, deadline_at=NOW))

    def test_an_untriggered_task_is_always_ready(self) -> None:
        """Most tasks are a line in a list and want no notification at all."""
        assert is_ready_to_confirm(task(trigger="none", place_id=None))

    def test_only_place_triggers_need_a_place(self) -> None:
        assert needs_place("arrive")
        assert needs_place("leave")
        assert not needs_place("time")
        assert not needs_place("none")


class TestParsingWhatArrives:
    def test_an_unknown_trigger_becomes_none_rather_than_a_guess(self) -> None:
        """A model inventing "onLeaving" must not fire on the wrong edge."""
        junk: list[object] = ["onLeaving", "ARRIVE", "", None, 7, {}]
        for bad in junk:
            assert trigger_of(bad) == "none"

    def test_known_triggers_survive(self) -> None:
        for good in ("none", "arrive", "leave", "time"):
            assert trigger_of(good) == good

    def test_an_unknown_importance_becomes_normal(self) -> None:
        """So an invented "urgent" cannot nag every five minutes at 3am."""
        invented: list[object] = ["urgent", "CRITICAL", "", None, 3]
        for bad in invented:
            assert machine.importance_of(bad) == "normal"

    def test_known_importances_survive(self) -> None:
        for good in ("normal", "important", "medical"):
            assert machine.importance_of(good) == good


class TestTheNagLoop:
    def test_a_trigger_starts_chasing_from_every_waiting_state(self) -> None:
        waiting: list[machine.State] = ["accepted", "promised", "due_soon", "overdue"]
        for state in waiting:
            assert machine.next_state(state, "triggered") == "nagging"

    def test_a_second_trigger_restarts_rather_than_being_refused(self) -> None:
        """Leaving the office twice in an evening is two triggers."""
        assert machine.next_state("nagging", "triggered") == "nagging"

    def test_normal_tasks_are_chased_every_fifteen_minutes(self) -> None:
        assert machine.nag_interval_for("normal") == dt.timedelta(minutes=15)

    def test_important_and_medical_are_chased_every_five(self) -> None:
        assert machine.nag_interval_for("important") == dt.timedelta(minutes=5)
        assert machine.nag_interval_for("medical") == dt.timedelta(minutes=5)

    def test_chasing_continues_until_it_is_done(self) -> None:
        """No cap, which is what was asked for. Snoozing is the relief valve."""
        assert machine.DEFAULT_POLICY.max_nags is None
        assert machine.next_nag_at(last_nag_at=NOW, count=500, importance="normal") is not None

    def test_the_cadence_resumes_rather_than_catching_up(self) -> None:
        """Measured from the last nag, so a phone that was off does not fire
        twelve times the moment it comes back."""
        last = NOW - dt.timedelta(hours=3)
        due = machine.next_nag_at(last_nag_at=last, count=1, importance="normal")
        assert due == last + dt.timedelta(minutes=15)

    def test_a_cap_stops_it_when_one_is_set(self) -> None:
        capped = machine.Policy(max_nags=3)
        at_cap = machine.next_nag_at(last_nag_at=NOW, count=3, importance="normal", policy=capped)
        under = machine.next_nag_at(last_nag_at=NOW, count=2, importance="normal", policy=capped)
        assert at_cap is None
        assert under is not None

    def test_snoozing_stops_the_cadence_without_finishing_the_task(self) -> None:
        after = machine.next_state("nagging", "snoozed")
        assert after == "accepted"
        assert after not in machine.TERMINAL
        assert machine.is_live(after)

    def test_a_snooze_is_longer_than_the_wait_it_replaces(self) -> None:
        each: list[machine.Importance] = ["normal", "important", "medical"]
        for importance in each:
            gap = machine.snooze_until(NOW, importance) - NOW
            assert gap > machine.nag_interval_for(importance)

    def test_nothing_ignores_the_night_any_more(self) -> None:
        """Medical used to, and a dose deferred until morning is the
        reminder failing at its job. That argument has not changed; what
        changed is what it was paying for.

        The exemption was affordable while nothing medical could be created
        without somebody being asked. Everything is created now, so the
        loudest thing the product can do became something it can do by
        mistake — a 3 AM alarm about somebody else's tablets, from a
        misheard line. A medical reminder that is wrong now waits until
        morning to be wrong.
        """
        for importance in ("medical", "important", "normal"):
            assert not machine.ignores_quiet_hours(importance)

    def test_being_done_is_reachable_from_chasing(self) -> None:
        assert machine.next_state("nagging", "completed") == "completed"

    def test_chasing_can_still_go_overdue(self) -> None:
        assert machine.next_state("nagging", "deadline_passed") == "overdue"

    def test_chasing_can_be_cancelled(self) -> None:
        """`nagging` is live, so the blanket live-state exits apply to it."""
        assert machine.next_state("nagging", "cancelled") == "cancelled"

"""The state machine and the reminder policy, with no database in sight.

Two things are being protected here.

The first is the lifecycle: an obligation must not be able to reach a state by
a route nobody designed, and a finished one must never acquire new reminders.

The second is **restraint**, and it is the one that decides whether anybody
leaves this feature switched on. An assistant that turns ordinary
conversation into reminders gets muted, and a muted assistant reminds nobody
of anything. So the negative corpus below is not a nice-to-have — it is the
test that matters most in this file.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import replace
from typing import Any

import pytest

from toktok.core.commitments import triage
from toktok.core.obligations import (
    DEFAULT_POLICY,
    GIVEN_UP,
    LIVE,
    TERMINAL,
    IllegalTransitionError,
    Policy,
    deadline_reminders,
    defer_past_quiet,
    due_soon_at,
    is_quiet,
    next_nudge_at,
    next_overdue_at,
    next_state,
    schedule_for,
    with_event,
)

NOW = dt.datetime(2026, 10, 1, 9, 0, tzinfo=dt.UTC)


# ---------------------------------------------------------------- the gate


class TestAssignmentDetection:
    """The gap that made Example 1 fail at step one.

    "Please complete this task by tomorrow at 11:00 AM" has no question mark,
    no opening interrogative and no first-person commitment, so the old gate
    returned nothing and the message never reached a model.
    """

    def test_the_example_from_the_specification(self) -> None:
        assert "assignment" in triage("Please complete this task by tomorrow at 11:00 AM").kinds

    @pytest.mark.parametrize(
        "text",
        [
            "Please review the deck",
            "Can you send me the report",
            "Could you look at the migration",
            "I need you to finish the login screen",
            "Make sure you deploy before the demo",
            "You need to update the dependencies",
            "Kindly share the invoice",
            "This one is assigned to you",
        ],
    )
    def test_the_many_ways_people_ask(self, text: str) -> None:
        assert "assignment" in triage(text).kinds

    def test_an_assignment_needs_no_deadline(self) -> None:
        """Deliberately unlike `promise`.

        A promise with no deadline gives us nothing to remind anybody at. An
        assignment with no deadline still needs an answer, and the deadline
        often arrives in the reply.
        """
        assert "assignment" in triage("Please take a look at this when you can").kinds

    def test_a_hypothetical_ask_is_not_an_assignment(self) -> None:
        assert "assignment" not in triage("If you could maybe look at it sometime").kinds


class TestCompletionDetection:
    @pytest.mark.parametrize(
        "text",
        [
            "I finished the database work",
            "done with the frontend",
            "I have completed the migration",
            "I've deployed it",
            "it's live now",
            "sent it over",
        ],
    )
    def test_work_reported_as_finished(self, text: str) -> None:
        assert "completion" in triage(text).kinds

    def test_a_report_about_the_past_is_not_a_completion(self) -> None:
        """ "I sent it yesterday" is history, not the closing of something open.

        Treating it as a completion would silently stop reminders for work
        that is still outstanding.
        """
        assert "completion" not in triage("I sent it yesterday as agreed").kinds

    def test_a_future_promise_is_not_a_completion(self) -> None:
        kinds = triage("I will finish it by tomorrow").kinds
        assert "completion" not in kinds
        assert "promise" in kinds


class TestCancellationDetection:
    @pytest.mark.parametrize(
        "text", ["never mind, drop it", "cancel that please", "this is no longer needed"]
    )
    def test_calling_something_off(self, text: str) -> None:
        assert "cancellation" in triage(text).kinds


class TestOrdinaryConversationProducesNothing:
    """The safety requirement, as a corpus.

    Every line here is a real shape of chat. Any one of them producing a kind
    means somebody gets a reminder about nothing, and the second time that
    happens they turn the feature off.
    """

    @pytest.mark.parametrize(
        "text",
        [
            "haha that is funny",
            "see you at lunch",
            "good morning everyone",
            "thanks, appreciated",
            "I am on my way",
            "the weather is terrible today",
            "congratulations on the launch",
            "sorry I'm in a meeting right now",
            "let me know how it goes",  # not an ask of anybody in particular
            "that makes sense to me",
            "ok",
            "👍",
            "I think the design looks better in blue",
            "we had a good quarter",
            "I was going to say the same thing",
        ],
    )
    def test_nothing_is_detected(self, text: str) -> None:
        assert triage(text).kinds == frozenset()


# ------------------------------------------------------- the state machine


class TestTheLifecycle:
    def test_example_one_end_to_end(self) -> None:
        """Assignment, silence, acceptance with a deadline, completion."""
        state: Any = "waiting_for_response"
        state = next_state(state, "promised")
        assert state == "promised"
        state = next_state(state, "deadline_approaching")
        assert state == "due_soon"
        state = next_state(state, "completed")
        assert state == "completed"

    def test_a_bare_acceptance_lands_on_accepted(self) -> None:
        # "Ok, will do" — the deadline is inherited from the assignment.
        assert next_state("waiting_for_response", "accepted") == "accepted"

    def test_a_deadline_stated_later_moves_accepted_to_promised(self) -> None:
        assert next_state("accepted", "promised") == "promised"

    def test_silence_ends_at_unacknowledged_not_in_a_loop(self) -> None:
        assert next_state("waiting_for_response", "nudge_cap_reached") == "unacknowledged"

    def test_a_missed_deadline_becomes_overdue_then_abandoned(self) -> None:
        assert next_state("promised", "deadline_passed") == "overdue"
        assert next_state("overdue", "overdue_cap_reached") == "abandoned"

    def test_overdue_work_can_still_be_completed(self) -> None:
        assert next_state("overdue", "completed") == "completed"

    def test_work_can_be_finished_without_ever_replying(self) -> None:
        # Somebody who just does the thing has not done something anomalous.
        assert next_state("waiting_for_response", "completed") == "completed"

    @pytest.mark.parametrize("state", sorted(LIVE))
    def test_anything_live_can_be_cancelled_or_reassigned(self, state: Any) -> None:
        assert next_state(state, "cancelled") == "cancelled"
        assert next_state(state, "reassigned") == "reassigned"

    @pytest.mark.parametrize("state", sorted(TERMINAL - GIVEN_UP))
    def test_nothing_decided_can_be_moved(self, state: Any) -> None:
        """An ending somebody decided is an ending.

        Without this a model that decides a completed task was just accepted
        would quietly resurrect it, and the owner would be reminded about work
        they finished last week.

        `GIVEN_UP` is excluded, and the exclusion is the point of the next
        two tests: `abandoned` and `unacknowledged` are the endings nobody
        chose — the chasing stopped, the work did not go away — so they are
        the two that can come back.
        """
        for event in ("accepted", "promised", "completed", "deadline_passed", "revived"):
            with pytest.raises(IllegalTransitionError):
                next_state(state, event)

    @pytest.mark.parametrize("state", sorted(GIVEN_UP))
    def test_an_ending_nobody_chose_can_come_back(self, state: Any) -> None:
        """ "No, chase me about this again."

        Reachable because the reminder surface has only four statuses and no
        word for "given up on chasing": such a row reports as `pending`
        there, so a client may act on it, and acting has to work. See
        `modules/reminders/as_obligations`.
        """
        assert next_state(state, "revived") == "accepted"

    @pytest.mark.parametrize("state", sorted(GIVEN_UP))
    def test_and_can_still_be_finished(self, state: Any) -> None:
        # "I gave up chasing you and you did it anyway" is a completion, not
        # an anomaly — the same argument as `overdue` being completable.
        assert next_state(state, "completed") == "completed"

    @pytest.mark.parametrize("state", sorted(GIVEN_UP))
    def test_but_is_not_simply_accepted_again(self, state: Any) -> None:
        """Reviving is its own event, and that is deliberate.

        A model reading "ok, will do" must not resurrect something that was
        given up on weeks ago — only a person asking for it can, which is
        what makes `revived` worth a word of its own rather than widening
        `accepted`.
        """
        for event in ("accepted", "promised", "deadline_passed"):
            with pytest.raises(IllegalTransitionError):
                next_state(state, event)

    def test_an_unrelated_reply_has_no_event_at_all(self) -> None:
        """The protection that matters most.

        "Sorry, I'm in a meeting" must not accept a task. There is no event
        for it — the gate finds nothing, so nothing is applied, so the
        obligation stays `waiting_for_response` and keeps nudging.
        """
        assert triage("Sorry, I'm in a meeting right now").kinds == frozenset()

    def test_a_new_phase_starts_its_reminder_count_over(self) -> None:
        # Carrying the waiting-for-response count into the deadline reminders
        # would silence them before they began.
        moved = with_event(
            schedule_for(
                state="waiting_for_response",
                created_at=NOW,
                deadline_at=None,
                reminder_count=3,
                now=NOW,
            ),
            "promised",
        )
        assert moved.state == "promised"
        assert moved.reminder_count == 0


# ----------------------------------------------------------- the reminders


class TestWaitingForResponseNudges:
    """The unanswered-ask cadence, which changed at both ends.

    It was: twenty minutes, then every thirty, four times, then one
    escalation to the asker and silence. Both ends were wrong.

    Twenty minutes chases somebody about a message they may not have
    finished reading — and the asker, who is the person actually waiting,
    heard nothing at all until the fourth nudge had been ignored, by which
    time the common outcome was them assuming it had been handled.

    It is now: the asker's own wait, four hours by default, and then every
    fifteen minutes until the question is answered or called off. Both people
    hear about it each time, in opposite sentences — see the sweep.
    """

    def test_the_first_nudge_waits_four_hours(self) -> None:
        """Long enough that a normal conversation answers itself.

        Most questions never need a reminder at all, which is the reason the
        first one is a wait rather than an interval.
        """
        assert next_nudge_at(created_at=NOW, count=0) == NOW + dt.timedelta(hours=4)

    def test_then_every_fifteen_minutes(self) -> None:
        assert next_nudge_at(created_at=NOW, count=1, last_nudge_at=NOW) == NOW + dt.timedelta(
            minutes=15
        )
        assert next_nudge_at(created_at=NOW, count=9, last_nudge_at=NOW) == NOW + dt.timedelta(
            minutes=15
        )

    def test_the_interval_runs_from_the_last_nudge_not_from_the_question(self) -> None:
        """Otherwise a missed sweep makes a row retroactively overdue.

        The old arithmetic was `created_at + first + interval * count`, so a
        question asked three days ago and nudged a minute ago came out three
        days overdue and fired again immediately. Measuring from the last
        nudge makes a missed pass cost one interval rather than all of them.
        """
        long_ago = NOW - dt.timedelta(days=3)
        recent = NOW - dt.timedelta(minutes=1)

        due = next_nudge_at(created_at=long_ago, count=40, last_nudge_at=recent)

        assert due == recent + dt.timedelta(minutes=15)

    def test_it_does_not_stop(self) -> None:
        """Uncapped, and that is the decision rather than a missing number.

        A question that stops being asked about is one that quietly stopped
        mattering, which is the opposite of what tracking it was for. The
        exits are a reply or the asker calling it off, both of which are
        somebody's decision.
        """
        assert next_nudge_at(created_at=NOW, count=400, last_nudge_at=NOW) is not None
        assert DEFAULT_POLICY.max_nudges is None

    def test_only_when_i_ask_says_nothing(self) -> None:
        # The asker's setting, and the one value that returns to silence.
        quiet = replace(DEFAULT_POLICY, first_nudge=None)

        assert next_nudge_at(created_at=NOW, count=0, policy=quiet) is None
        assert next_nudge_at(created_at=NOW, count=5, policy=quiet, last_nudge_at=NOW) is None

    def test_a_cap_can_be_put_back_and_still_escalates_once(self) -> None:
        """The escalation path is kept reachable rather than deleted.

        Nothing sets a cap today, so `nudge_cap_reached` is unreachable with
        the shipped policy. It stays wired because a deployment that wants a
        ceiling should get the old behaviour at it — one escalation, then
        silence — rather than a cap that stops the nudging and tells nobody.
        """
        capped = replace(DEFAULT_POLICY, max_nudges=4)

        assert next_nudge_at(created_at=NOW, count=4, policy=capped, last_nudge_at=NOW) is None

        spent = schedule_for(
            state="waiting_for_response",
            created_at=NOW,
            deadline_at=None,
            reminder_count=4,
            now=NOW,
            policy=capped,
        )
        assert spent.next_reminder_at is None
        assert spent.escalate is True


class TestDeadlineReminders:
    def test_three_touches_at_widening_distance(self) -> None:
        deadline = NOW + dt.timedelta(days=3)
        assert len(deadline_reminders(deadline_at=deadline, now=NOW)) == 3

    def test_lead_times_already_past_are_dropped(self) -> None:
        """A "due in 24 hours" reminder sent an hour before is worse than none."""
        deadline = NOW + dt.timedelta(hours=3)
        due = deadline_reminders(deadline_at=deadline, now=NOW)
        assert all(at > NOW for at in due)
        assert len(due) == 2  # the 24-hour one is gone

    def test_a_close_deadline_gets_one_reminder_not_three(self) -> None:
        deadline = NOW + dt.timedelta(minutes=10)
        assert deadline_reminders(deadline_at=deadline, now=NOW) == [deadline]

    def test_a_deadline_already_past_schedules_nothing(self) -> None:
        assert deadline_reminders(deadline_at=NOW - dt.timedelta(hours=1), now=NOW) == []

    def test_an_agreement_with_no_deadline_still_starts_asking(self) -> None:
        """This asserted silence, and silence was the bug.

        The reasoning was sound about half of it: a task with no "by when"
        has no deadline, and inventing one would invent a fact about the
        work. But it concluded that there was therefore nothing to remind
        about — and "call the bank" is a thing somebody asked to be reminded
        of. Saying nothing decided on their behalf that they did not mean it.

        So it is scheduled, from the delay the person chose, and `deadline_at`
        stays null: a reminder time, not an invented due date. The one way
        back to silence is choosing it — see
        `test_an_open_task_is_not_silent.py`.
        """
        plan = schedule_for(
            state="accepted", created_at=NOW, deadline_at=None, reminder_count=0, now=NOW
        )

        assert plan.next_reminder_at == NOW + dt.timedelta(hours=1)

    def test_a_place_trigger_with_no_deadline_still_schedules_nothing(self) -> None:
        # The half that was right. A place trigger's reminder is a doorway,
        # and a timer beside it would fire at a desk about somewhere the
        # person had not been.
        plan = schedule_for(
            state="accepted",
            created_at=NOW,
            deadline_at=None,
            reminder_count=0,
            now=NOW,
            watched_place=True,
        )

        assert plan.next_reminder_at is None


class TestOverdueNudges:
    def test_three_widening_steps_through_the_first_day(self) -> None:
        deadline = NOW
        assert next_overdue_at(deadline_at=deadline, count=0) == NOW + dt.timedelta(minutes=15)
        assert next_overdue_at(deadline_at=deadline, count=1) == NOW + dt.timedelta(hours=2)
        assert next_overdue_at(deadline_at=deadline, count=2) == NOW + dt.timedelta(days=1)

    def test_and_then_the_ordinary_chase_rather_than_silence(self) -> None:
        """This asserted `None` after three, and silence was the wrong end.

        "An overdue task ignored three times is a conversation to have rather
        than a notification to repeat" is true of work somebody else assigned
        and chased. It is false of the common case — work the person still
        means to do and has lost track of — and there the product went quiet
        at exactly the moment it was most needed.

        So after the first day it falls through to the same fifteen minutes
        everything else is chased on, measured from the last nudge so a task
        a week late is due in fifteen minutes rather than a week ago.
        """
        a_week_late = NOW - dt.timedelta(days=7)
        recently = NOW - dt.timedelta(minutes=1)

        due = next_overdue_at(deadline_at=a_week_late, count=9, last_nudge_at=recently)

        assert due == recently + DEFAULT_POLICY.nag_interval

    def test_a_cap_can_be_put_back_and_still_escalates(self) -> None:
        # Kept reachable rather than deleted, so a deployment that wants the
        # old silence gets the escalation that went with it.
        capped = replace(DEFAULT_POLICY, max_overdue_nudges=3)

        assert next_overdue_at(deadline_at=NOW, count=3, policy=capped) is None

        spent = schedule_for(
            state="overdue",
            created_at=NOW,
            deadline_at=NOW,
            reminder_count=3,
            now=NOW,
            policy=capped,
        )
        assert spent.next_reminder_at is None
        assert spent.escalate is True


class TestQuietHours:
    @pytest.mark.parametrize("hour", [21, 23, 0, 3, 7])
    def test_the_night_is_quiet(self, hour: int) -> None:
        assert is_quiet(NOW.replace(hour=hour))

    @pytest.mark.parametrize("hour", [8, 12, 17, 20])
    def test_the_day_is_not(self, hour: int) -> None:
        assert not is_quiet(NOW.replace(hour=hour))

    def test_something_due_at_night_is_deferred_to_morning(self) -> None:
        """Deferred, never dropped. A missed deadline still exists at eight."""
        at_two_am = NOW.replace(hour=2, minute=30)
        assert defer_past_quiet(at_two_am) == at_two_am.replace(hour=8, minute=0, second=0)

    def test_something_due_late_evening_waits_for_the_next_morning(self) -> None:
        at_ten_pm = NOW.replace(hour=22, minute=15)
        deferred = defer_past_quiet(at_ten_pm)
        assert deferred.hour == 8
        assert deferred.date() == (NOW + dt.timedelta(days=1)).date()

    def test_daytime_is_never_moved(self) -> None:
        midday = NOW.replace(hour=12)
        assert defer_past_quiet(midday) == midday

    def test_nothing_is_ever_moved_earlier(self) -> None:
        for hour in range(24):
            moment = NOW.replace(hour=hour)
            assert defer_past_quiet(moment) >= moment


class TestFinishedWorkStopsReminding:
    @pytest.mark.parametrize("state", sorted(TERMINAL))
    def test_a_terminal_state_schedules_nothing(self, state: Any) -> None:
        plan = schedule_for(
            state=state,
            created_at=NOW,
            deadline_at=NOW + dt.timedelta(days=1),
            reminder_count=0,
            now=NOW,
        )
        assert plan.next_reminder_at is None
        assert plan.escalate is False


class TestThePolicyIsTunable:
    def test_intervals_come_from_the_policy_object(self) -> None:
        # The whole point of the dataclass: these move without a deploy.
        impatient = Policy(first_nudge=dt.timedelta(minutes=5), max_nudges=1)
        assert next_nudge_at(created_at=NOW, count=0, policy=impatient) == NOW + dt.timedelta(
            minutes=5
        )
        assert next_nudge_at(created_at=NOW, count=1, policy=impatient) is None

    def test_due_soon_is_a_day_before_by_default(self) -> None:
        deadline = NOW + dt.timedelta(days=3)
        assert due_soon_at(deadline) == deadline - dt.timedelta(hours=24)

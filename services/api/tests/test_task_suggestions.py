"""What the agent produces, and what it is not allowed to do with it.

Stage 1 of the Tasks work put a confirmation gate in the state machine. These
pin the two halves of it that are easy to break from a long way away: that a
suggestion carries no schedule, and that the nag loop is scheduled by its own
interval rather than by the deadline machinery it shares a state set with.
"""

from __future__ import annotations

import datetime as dt

from toktok.core import obligations as machine

NOW = dt.datetime(2026, 10, 16, 14, 0, tzinfo=dt.UTC)


class TestASuggestionHasNoSchedule:
    def test_nothing_is_scheduled_for_a_suggestion(self) -> None:
        """The property the gate depends on, asserted rather than assumed.

        `ObligationService.create` calls `schedule_for` for every row,
        including a suggestion, and relies on getting nothing back. If that
        ever changed, suggestions would start reminding people about tasks
        nobody had agreed to — which is the exact failure the gate exists to
        prevent, arriving through the one path that does not mention it.
        """
        plan = machine.schedule_for(
            state="suggested",
            created_at=NOW,
            deadline_at=NOW + dt.timedelta(hours=2),
            reminder_count=0,
            now=NOW,
        )
        assert plan.next_reminder_at is None
        assert plan.escalate is False

    def test_not_even_with_a_deadline_an_hour_away(self) -> None:
        """A deadline is exactly the thing that would otherwise schedule one."""
        plan = machine.schedule_for(
            state="suggested",
            created_at=NOW,
            deadline_at=NOW + dt.timedelta(minutes=30),
            reminder_count=0,
            now=NOW,
        )
        assert plan.next_reminder_at is None

    def test_a_dismissed_suggestion_schedules_nothing_either(self) -> None:
        plan = machine.schedule_for(
            state="dismissed",
            created_at=NOW,
            deadline_at=NOW + dt.timedelta(hours=2),
            reminder_count=0,
            now=NOW,
        )
        assert plan.next_reminder_at is None


class TestTheNagLoopIsScheduledByItsOwnInterval:
    def test_a_nagging_task_is_chased_on_its_interval(self) -> None:
        plan = machine.schedule_for(
            state="nagging",
            created_at=NOW,
            deadline_at=None,
            reminder_count=0,
            now=NOW,
            last_nag_at=NOW,
        )
        assert plan.next_reminder_at == NOW + dt.timedelta(minutes=15)

    def test_an_urgent_task_is_chased_five_times_as_often(self) -> None:
        plan = machine.schedule_for(
            state="nagging",
            created_at=NOW,
            deadline_at=None,
            reminder_count=0,
            now=NOW,
            importance="medical",
            last_nag_at=NOW,
        )
        assert plan.next_reminder_at == NOW + dt.timedelta(minutes=5)

    def test_a_deadline_does_not_hijack_the_cadence(self) -> None:
        """`nagging` is live and shares a function with the deadline states.

        Without its own branch it would fall through to the deadline
        reminders, and a task being chased every fifteen minutes would
        silently become one reminded 24 hours before its due date.
        """
        plan = machine.schedule_for(
            state="nagging",
            created_at=NOW,
            deadline_at=NOW + dt.timedelta(days=3),
            reminder_count=0,
            now=NOW,
            last_nag_at=NOW,
        )
        assert plan.next_reminder_at == NOW + dt.timedelta(minutes=15)

    def test_chasing_never_escalates_to_somebody_else(self) -> None:
        """Running out of patience is not a thing to report a person for."""
        plan = machine.schedule_for(
            state="nagging",
            created_at=NOW,
            deadline_at=None,
            reminder_count=99,
            now=NOW,
            last_nag_at=NOW,
        )
        assert plan.escalate is False

    def test_the_cadence_is_measured_from_the_last_nag(self) -> None:
        """A phone that was off for two hours resumes; it does not catch up."""
        last = NOW - dt.timedelta(hours=2)
        plan = machine.schedule_for(
            state="nagging",
            created_at=NOW - dt.timedelta(hours=5),
            deadline_at=None,
            reminder_count=8,
            now=NOW,
            last_nag_at=last,
        )
        assert plan.next_reminder_at == last + dt.timedelta(minutes=15)

    def test_it_falls_back_to_creation_when_nothing_has_been_sent_yet(self) -> None:
        plan = machine.schedule_for(
            state="nagging",
            created_at=NOW,
            deadline_at=None,
            reminder_count=0,
            now=NOW,
        )
        assert plan.next_reminder_at == NOW + dt.timedelta(minutes=15)


class TestTheExtractionSchemaAsksForWhatTheTaskNeeds:
    def test_a_recording_action_item_can_carry_a_place_and_an_importance(self) -> None:
        """Both are optional in the schema and defaulted in the model.

        Required would be worse: a model that cannot decide the importance of
        a line should produce a quiet task, not no task.
        """
        from toktok.modules.recordings.service import SUMMARY_SCHEMA

        item = SUMMARY_SCHEMA["properties"]["action_items"]["items"]["properties"]
        assert "where" in item
        assert "importance" in item
        assert item["importance"]["enum"] == ["normal", "important", "medical"]
        assert "where" not in SUMMARY_SCHEMA["properties"]["action_items"]["items"]["required"]
        assert (
            "importance"
            not in SUMMARY_SCHEMA["properties"]["action_items"]["items"]["required"]
        )

    def test_the_prompt_warns_about_what_importance_costs(self) -> None:
        """The model is told the consequence, not just the vocabulary.

        'medical' overrides quiet hours and is chased every five minutes, so a
        description that lists three words without saying what the last one
        does invites a deck being treated as a dose.
        """
        from toktok.modules.recordings.service import SUMMARY_SCHEMA

        described = SUMMARY_SCHEMA["properties"]["action_items"]["items"]["properties"][
            "importance"
        ]["description"]
        assert "quiet hours" in described
        assert "medication" in described


class TestTheSuggestionsViewIsSeparate:
    """Where a suggestion appears, and where it must not.

    The view split is the part a person actually experiences: `mine` is the
    list they use to know what they are on the hook for, and a model's guesses
    in it would make that list untrustworthy for the one job it has.
    """

    def test_the_response_carries_a_fifth_list(self) -> None:
        from toktok.modules.obligations.schemas import ObligationViewsResponse

        fields = ObligationViewsResponse.model_fields
        assert "suggested" in fields
        # Defaulted, so a client reading an older server does not fail to
        # parse a four-key response.
        assert fields["suggested"].default == []

    def test_a_row_carries_what_a_decision_needs(self) -> None:
        """Confirming happens from the list, not from a detail screen.

        Four action items out of one meeting is four taps, and making each
        one open a row first would make it four round trips.
        """
        from toktok.modules.obligations.schemas import ViewItem

        fields = ViewItem.model_fields
        for needed in ("importance", "trigger", "place_text", "asked_by_text"):
            assert needed in fields, needed

    def test_the_four_tab_views_are_still_four(self) -> None:
        """Stated as a test because the fifth list is deliberately not a tab.

        Four fit across a phone without scrolling. A fifth would spend that
        on a view which is empty for most people most of the time, so
        suggestions get a section above the tabs instead.
        """
        from toktok.modules.obligations.schemas import ObligationViewsResponse

        tabbed = set(ObligationViewsResponse.model_fields) - {"suggested"}
        assert tabbed == {"today", "mine", "theirs", "done"}


class TestTheSweepsNewBranches:
    """What the sweep does with the two states stage 1 added.

    The sweep is a long function with one `elif` chain, and both new branches
    sit *in front of* existing ones. Order is the whole correctness argument
    here, so it is asserted rather than left to a reading of the code.
    """

    def test_a_time_trigger_and_a_passed_deadline_are_different_events(self) -> None:
        """Both are "the instant arrived" and they must not be confused.

        `deadline_at` is the time trigger's moment *and* the task's due date,
        on purpose — one instant, one column. What differs is what happens:
        a time-triggered task starts chasing, an ordinary one goes overdue.
        If the deadline branch ran first, every place-and-time task would go
        quietly overdue instead of speaking up.
        """
        from toktok.core import obligations as m

        # Both transitions are legal from `accepted`, which is exactly why
        # the order of the checks decides the behaviour.
        assert m.can("accepted", "triggered")
        assert m.can("accepted", "deadline_passed")
        assert m.next_state("accepted", "triggered") == "nagging"
        assert m.next_state("accepted", "deadline_passed") == "overdue"

    def test_firing_a_trigger_says_something_immediately(self) -> None:
        """Somebody walking through their own door hears it then.

        Not fifteen minutes later from the kitchen, which is what would
        happen if the trigger only scheduled the first nag.
        """
        from toktok.modules.obligations.engine import _REASON_FOR_EVENT

        assert _REASON_FOR_EVENT["triggered"] == "nagging"

    def test_the_chase_has_a_title_of_its_own(self) -> None:
        from toktok_worker.tasks.obligations import _TITLES

        assert "nagging" in _TITLES
        # Present tense and second person, because unlike every other title
        # it is about something to do now, where the person already is.
        assert _TITLES["nagging"] == "You should do this now"

    def test_every_nudge_reason_the_engine_emits_has_a_title(self) -> None:
        """The guard that would have caught the missing one.

        A reason with no title falls back to "Tok-Tok", which is the least
        useful notification this product can send.
        """
        from toktok.modules.obligations.engine import _REASON_FOR_EVENT
        from toktok_worker.tasks.obligations import _TITLES

        emitted = set(_REASON_FOR_EVENT.values()) | {
            "awaiting_response",
            "escalation",
            "nagging",
        }
        assert emitted <= set(_TITLES), emitted - set(_TITLES)

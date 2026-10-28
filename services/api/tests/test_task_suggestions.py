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
        assert "importance" not in SUMMARY_SCHEMA["properties"]["action_items"]["items"]["required"]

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
        # `asked_by_text` was in this list and has been removed: it had no
        # column behind it and nothing ever set it, so a client reading it
        # got null on every row for ever. `for_text` is the field that
        # actually carries a question — which of two people with one name a
        # task is for.
        for needed in ("importance", "trigger", "place_text", "for_text"):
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
        from toktok.modules.obligations.engine import (
            _REASON_COMING_ROUND,
            _REASON_FOR_EVENT,
        )
        from toktok_worker.tasks.obligations import _TITLES

        emitted = (
            set(_REASON_FOR_EVENT.values())
            # The reasons a reminder coming round goes out under, which used
            # to be the single literal "awaiting_response" for every state.
            | set(_REASON_COMING_ROUND.values())
            | {
                # Written out because these three are literals at their call
                # sites: the asker's half of the chase, the escalation a
                # restored cap would fire, and the completion.
                "still_waiting",
                "escalation",
                "done",
                "nagging",
            }
        )
        assert emitted <= set(_TITLES), emitted - set(_TITLES)


class TestTheFlagsTheFeatureNeeds:
    """Two switches that both defaulted off, and both hid working code.

    A Telugu recording produced a correct action item, the worker turned it
    into a `suggested` obligation, the row was stored with the right owner and
    the API returned it in the `suggested` view — and the phone showed
    nothing, because the screen that renders it was behind
    `obligations_ui_for_all`, which no deployment had ever set.

    Nothing reported it. There is no error in that chain: every layer did its
    job and the last one was told not to exist.

    These do not assert the production value — a test that reads the deployed
    config is a test of the deployment — but they do pin what each flag
    *controls*, so that the next person to find an invisible feature has
    somewhere to look.
    """

    def test_the_views_flag_gates_the_whole_tasks_screen(self) -> None:
        """Including the suggestions section, which is inside those views.

        The flag was written for a rollout of the four views as a
        *replacement* for the seven reminder categories, which deserved to be
        per-user. It is not a replacement any more: Tasks is built on those
        views, so gating them per user gates the feature.
        """
        from toktok.config import Settings

        off = Settings(
            database_url="postgresql+asyncpg://u:p@localhost/d",
            jwt_secret="x" * 40,
            run_worker_in_api=True,
            external_worker=False,
        )
        assert off.obligations_ui_enabled("01M3DH3W49GA359SC4Y6ZK8TN3") is False

        on = Settings(
            database_url="postgresql+asyncpg://u:p@localhost/d",
            jwt_secret="x" * 40,
            run_worker_in_api=True,
            external_worker=False,
            obligations_ui_for_all=True,
        )
        assert on.obligations_ui_enabled("01M3DH3W49GA359SC4Y6ZK8TN3") is True

    def test_a_named_user_is_enough_without_the_everybody_switch(self) -> None:
        """The per-user half still works, for a genuine staged rollout."""
        from toktok.config import Settings

        some = Settings(
            database_url="postgresql+asyncpg://u:p@localhost/d",
            jwt_secret="x" * 40,
            run_worker_in_api=True,
            external_worker=False,
            obligations_ui_for=["01AAA"],
        )
        assert some.obligations_ui_enabled("01AAA") is True
        assert some.obligations_ui_enabled("01BBB") is False

    def test_delivery_is_its_own_switch(self) -> None:
        """`obligations_notify` off means the sweep decides and says nothing.

        It even logs what it would have said. That was deliberate — flipping
        it is the moment real phones start buzzing — and it is the second
        thing a place-triggered task needs, because a task that cannot speak
        when it fires is not a feature.
        """
        from toktok.config import Settings

        quiet = Settings(
            database_url="postgresql+asyncpg://u:p@localhost/d",
            jwt_secret="x" * 40,
            run_worker_in_api=True,
            external_worker=False,
        )
        assert quiet.obligations_notify is False


class TestEveryChangeTheAppEmitsCanBeBroadcast:
    """A closed `Literal` that every mutating endpoint passes through.

    `ObligationChangedPayload.change` is validated, and the broadcast that
    validates it runs *after* the work is committed and *before* the response
    is returned. So a value missing from that list does not produce a wrong
    label on a socket message — it produces a 500 from the endpoint that did
    the work, with the row already moved.

    That is exactly what `confirmed` and `dismissed` did. The obligation
    changed state correctly in the database, the response never came back, and
    the phone showed nothing at all because the two call sites were also
    ignoring the error. Two bugs stacked so the first was invisible.

    ## Why this list is written out by hand

    The obvious test — every `machine.Event` must be broadcastable — is wrong,
    and asserting it told me so: six events are deliberately *translated*
    rather than passed through. `assigned` and `self_promised` are both
    reported as `created`; `deadline_approaching` becomes `due_soon`,
    `deadline_passed` becomes `overdue`, and the two caps become
    `unacknowledged` and `abandoned`. The mapping is a decision, not an
    oversight, so a test that demanded identity would be a test demanding the
    design be wrong.

    So this is a second hand-maintained list, in a different file from the
    first. That is the point: forgetting one is caught, and only forgetting
    both ships.
    """

    #: Every value the router and the engine actually pass to `_changed`.
    EMITTED = (
        # The endpoints, in the order they appear in the router.
        "triggered",
        "confirmed",
        "dismissed",
        "completed",
        "cancelled",
        "snoozed",
        "reassigned",
        "accepted",
        "declined",
        "updated",
        # And what the engine reports.
        "created",
        "promised",
        "due_soon",
        "overdue",
        "abandoned",
        "unacknowledged",
        # Off the list for good.
        "deleted",
    )

    def test_each_one_validates(self) -> None:
        """Built rather than compared, so a typo in either list fails here."""
        from toktok.realtime.events import ObligationChangedPayload

        for change in self.EMITTED:
            payload = ObligationChangedPayload(
                obligation_id="01TEST", change=change, state="accepted"
            )
            assert payload.change == change

    def test_a_value_nobody_emits_is_still_refused(self) -> None:
        """The strictness is the feature; this shows it is still on."""
        import pytest
        from pydantic import ValidationError

        from toktok.realtime.events import ObligationChangedPayload

        with pytest.raises(ValidationError):
            ObligationChangedPayload(obligation_id="01TEST", change="invented", state="accepted")

    def test_the_three_that_broke_are_among_them(self) -> None:
        assert {"confirmed", "dismissed", "triggered"} <= set(self.EMITTED)

    def test_and_the_fourth(self) -> None:
        """`deleted` went the same way, and this list did not catch it.

        Which is the honest verdict on two hand-maintained lists: the second
        one only helps if whoever adds an event remembers to update it, and
        that is the same memory the first list needed. So the real fix went
        in with this test — `change` is now the named `ObligationChange`
        everywhere it is passed, including the router's `_changed`, instead of
        a bare `str`. A value missing from the list is a type error at the
        call site now, which no amount of remembering is required for.

        This test stays because it checks something typing cannot: that the
        payload Pydantic actually builds accepts the value at runtime.
        """
        assert "deleted" in self.EMITTED


class TestACommitmentNeedsNoDeadline:
    """The rule that lost an eleven-second Telugu recording.

    One person asked another to bring tiffin. The summary was correct —
    "Speaker 1 asked Dinesh to bring tiffin when he comes" — and the action
    item list came back *empty*, with the model explaining that "no concrete
    commitments with deadlines were made".

    It had read the instructions as written. "Only things somebody actually
    agreed to do" alongside a **required** `due` field reads as "a commitment
    is a thing with a time on it", and most of what this product exists to
    catch has no time on it at all. The deadline was the missing part; the
    commitment was not.

    ## The same lesson, learned twice

    `who` was required for the same reason and lost a recording the same way:
    "I need to meet the colleague at Manikonda" produced no action item at
    all, only a line in the summary. A required `who` reads as "a commitment
    is a thing with a *named person* on it", and a first-person intention has
    no name to give — so the model dropped the item rather than inventing
    one.

    Only `what` is required now. Anything else required of an action item
    teaches the model a precondition for a commitment existing, and this
    class's two failures are what that costs.
    """

    def test_only_the_task_itself_is_required_of_an_action_item(self) -> None:
        from toktok.modules.recordings.service import SUMMARY_SCHEMA

        required = SUMMARY_SCHEMA["properties"]["action_items"]["items"]["required"]
        assert "due" not in required
        assert "due_at" not in required
        # And not `who`, for the same reason — see the class docstring.
        assert "who" not in required
        assert set(required) == {"what"}

    def test_the_prompt_says_a_deadline_is_optional(self) -> None:
        from toktok.modules.recordings.service import _summary_system

        said = _summary_system("en-IN")
        assert "NOT required" in said
        # And gives the example, because the abstract rule was already there
        # in spirit and did not survive contact with a real recording.
        assert "Bring tiffin when you come" in said

    def test_the_prompt_forbids_inventing_a_time_instead(self) -> None:
        """The failure mode the fix could have introduced.

        Telling a model that items without deadlines are welcome, without
        also telling it not to make one up, trades an empty list for a
        reminder at a time nobody agreed to.
        """
        said = _summary_system_for_test()
        assert "do not invent a time" in said
        assert "null" in said


def _summary_system_for_test() -> str:
    from toktok.modules.recordings.service import _summary_system

    return _summary_system("en-IN")


class TestWhoTheTaskIsFor:
    def test_the_reader_is_named_in_the_prompt(self) -> None:
        """So a request by name is recognisable as the reader's own.

        `_known_to` lists the people somebody shares a conversation with,
        which never includes themselves — so the reader's own name resolves
        to nobody and falls through to the unresolved-speaker branch. That
        branch happens to assign the right owner, for the wrong reason and
        with a log line saying it failed.
        """
        from toktok.modules.recordings.service import _summary_system

        said = _summary_system("en-IN", reader="Dinesh")
        assert "Dinesh" in said
        assert "for_me" in said
        # Named rather than addressed: the transcript says "Dinesh", not "you".
        assert "named rather than addressed" in said

    def test_the_schema_has_somewhere_to_put_the_answer(self) -> None:
        from toktok.modules.recordings.service import SUMMARY_SCHEMA

        properties = SUMMARY_SCHEMA["properties"]["action_items"]["items"]["properties"]
        assert properties["for_me"]["type"] == "boolean"

    def test_somebody_elses_task_is_still_listed(self) -> None:
        """With `for_me` false, rather than dropped.

        A meeting where three people take things on is three items; only one
        of them is the reader's, and the other two are still what happened.
        """
        from toktok.modules.recordings.service import _summary_system

        assert "with `for_me` false" in _summary_system("en-IN", reader="Dinesh")


class TestTheTranscriptKeepsItsScript:
    """A Telugu recording came back in Latin letters mixed with English.

    The instruction said nothing about script, and a transliteration is what
    a model produces when left to choose. It is unreadable to the person who
    spoke it — and the transcript is the one artefact here that is meant to be
    a record of what was actually said.
    """

    def test_transliteration_is_forbidden(self) -> None:
        from toktok.modules.recordings.service import _TRANSCRIBE

        assert "Never transliterate" in _TRANSCRIBE
        assert "Latin letters" in _TRANSCRIBE

    def test_each_language_is_named_with_its_script(self) -> None:
        from toktok.modules.recordings.service import _TRANSCRIBE

        for pair in ("Telugu in Telugu script", "Hindi in Devanagari", "English in Latin"):
            assert pair in _TRANSCRIBE

    def test_translation_is_forbidden_too(self) -> None:
        """A different failure with the same cause.

        "Write it in the reader's language" belongs to the summary, which is
        a separate call. Applied to a transcript it would replace the record
        of what was said with a rendering of it.
        """
        from toktok.modules.recordings.service import _TRANSCRIBE, _summary_system

        assert "Do not translate" in _TRANSCRIBE
        # And the summary prompt now says which half it is talking about.
        assert "not to the transcript" in _summary_system("en-IN")

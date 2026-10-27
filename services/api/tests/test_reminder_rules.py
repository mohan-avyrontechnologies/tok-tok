"""The reminder grammar, against a fixed clock.

Pure functions, no database and no infrastructure, so these run in the
default suite. Every test pins ``now`` explicitly: "tomorrow at 10 AM" is
only checkable if the test controls what today is, and a suite that used the
real clock would start failing on a Sunday or in a different month.

The reference moment throughout is **Sunday 20 September 2026, 14:00 IST**.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tests.conftest import a_zone_where_it_is_midday
from toktok.core import reminders as rules

TZ = "Asia/Kolkata"
ZONE = rules.resolve_zone(TZ)

# Sunday 20 Sep 2026, 14:00 IST == 08:30 UTC.
NOW = dt.datetime(2026, 9, 20, 8, 30, tzinfo=dt.UTC)


def local(request_due: dt.datetime | None) -> dt.datetime:
    """A due instant as the user's own wall clock reads it.

    Takes the optional type the parser actually returns and asserts here, so
    the fourteen call sites do not each have to narrow it. A parse that
    declined to resolve a time then fails on this line, naming the problem,
    rather than further down on an attribute of None.
    """
    assert request_due is not None, "expected the parser to resolve a time"
    return request_due.astimezone(ZONE)


def parse(text: str) -> rules.ReminderRequest:
    return rules.parse(text, now=NOW, timezone=TZ)


class TestTheBriefsExamples:
    """Every example the feature was specified with, verbatim."""

    def test_tomorrow_at_a_time(self) -> None:
        result = parse("Remind me tomorrow at 10 AM to call Abhilash.")
        assert result.action == "create"
        assert result.title == "Call Abhilash"
        assert local(result.due_at).strftime("%a %d %b %H:%M") == "Mon 21 Sep 10:00"
        assert result.recurrence is None

    def test_today_at_a_time(self) -> None:
        result = parse("Remind me today at 8 PM to submit the report.")
        assert result.title == "Submit the report"
        assert local(result.due_at).strftime("%a %d %b %H:%M") == "Sun 20 Sep 20:00"

    def test_a_relative_duration(self) -> None:
        result = parse("Remind me in 30 minutes to check the server.")
        assert result.title == "Check the server"
        assert result.due_at == NOW + dt.timedelta(minutes=30)

    def test_a_weekly_repeat(self) -> None:
        result = parse("Remind me every Monday at 9 AM about the team meeting.")
        assert result.title == "Team meeting"
        assert result.recurrence == rules.Recurrence("weekly", by_weekday=(0,), hour=9, minute=0)
        # The first firing is the coming Monday, not today.
        assert local(result.due_at).strftime("%a %d %b %H:%M") == "Mon 21 Sep 09:00"

    def test_an_explicit_date(self) -> None:
        result = parse("Remind me on September 25 at 6 PM to pay the electricity bill.")
        assert result.title == "Pay the electricity bill"
        assert local(result.due_at).strftime("%a %d %b %H:%M") == "Fri 25 Sep 18:00"


class TestNaturalDates:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("Remind me in 2 hours to check the build", "Sun 20 Sep 16:00"),
            ("Remind me tonight to lock up", "Sun 20 Sep 20:00"),
            ("Remind me tomorrow evening to water the plants", "Mon 21 Sep 18:00"),
            ("Remind me on Friday at 6 PM to call mom", "Fri 25 Sep 18:00"),
            ("Remind me next Monday at 9 AM to file the return", "Mon 28 Sep 09:00"),
            ("Remind me on 25 September at 7 AM to pack", "Fri 25 Sep 07:00"),
            ("Remind me at 11 PM to sleep", "Sun 20 Sep 23:00"),
            ("Remind me in 3 days at 10 AM to follow up", "Wed 23 Sep 10:00"),
        ],
    )
    def test_each_shape_lands_on_the_right_instant(self, text: str, expected: str) -> None:
        result = parse(text)
        assert result.due_at is not None, result.question
        assert local(result.due_at).strftime("%a %d %b %H:%M") == expected

    def test_a_named_day_that_already_passed_this_week_goes_to_next_week(self) -> None:
        """Today is Sunday; "Friday" means the Friday ahead, not two days ago."""
        result = parse("Remind me on Friday at 9 AM to send the invoice")
        assert local(result.due_at).strftime("%a %d %b") == "Fri 25 Sep"

    def test_a_clock_time_already_past_today_rolls_to_tomorrow(self) -> None:
        """It is 2 PM. "At 9 AM" cannot mean nine o'clock this morning."""
        result = parse("Remind me at 9 AM to stretch")
        assert local(result.due_at).strftime("%a %d %b %H:%M") == "Mon 21 Sep 09:00"

    def test_a_bare_evening_hour_is_read_as_the_evening(self) -> None:
        """ "At 6" in a reminder means six in the evening, not six at dawn."""
        result = parse("Remind me at 6 to leave")
        assert local(result.due_at).hour == 18

    def test_a_date_already_past_this_year_means_next_year(self) -> None:
        result = parse("Remind me on January 3 at 10 AM to renew the licence")
        assert local(result.due_at).year == 2027

    def test_an_impossible_date_is_not_a_reminder(self) -> None:
        result = parse("Remind me on February 30 at 10 AM to do the thing")
        assert result.needs_clarification


class TestRecurrence:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("Remind me every day at 9 AM to take the tablets", "Every day at 9:00 AM"),
            ("Remind me on weekdays at 8 AM to check email", "Every weekday at 8:00 AM"),
            ("Remind me every month at 10 AM to pay rent", "Every month on the 1st at 10:00 AM"),
            (
                "Remind me on the 5th of every month at 10 AM about the rent",
                "Every month on the 5th at 10:00 AM",
            ),
            (
                "Remind me every 2 weeks at 11 AM to water the plants",
                "Every 2 weeks at 11:00 AM",
            ),
        ],
    )
    def test_rules_describe_themselves_in_english(self, text: str, expected: str) -> None:
        result = parse(text)
        assert result.recurrence is not None, result.question
        assert result.recurrence.describe() == expected

    def test_a_repeat_with_no_clock_uses_a_stated_default(self) -> None:
        """ "Every Monday" gets 9 AM — and the card says so, which is the point.

        This is the one default in the module. It is defensible because the
        confirmation card shows "9:00 AM" before anything is created; a
        *one-off* with no time is refused outright instead.
        """
        result = parse("Remind me every Monday about the standup")
        assert result.recurrence is not None
        assert result.recurrence.hour == rules.DEFAULT_RECURRING_HOUR
        assert not result.needs_clarification

    def test_weekly_repeats_walk_the_calendar_not_a_fixed_offset(self) -> None:
        rule = rules.Recurrence("weekly", by_weekday=(0,), hour=9)
        first = rules.next_occurrence(rule, after=NOW, zone=ZONE)
        second = rules.next_occurrence(rule, after=first, zone=ZONE)
        assert local(first).weekday() == 0
        assert local(second).weekday() == 0
        # Both read 9 AM locally, which is the property that matters. The UTC
        # gap between them is only 168 hours while the offset stays put.
        assert local(first).hour == local(second).hour == 9

    def test_a_monthly_rule_on_the_31st_clamps_rather_than_skipping(self) -> None:
        """February has no 31st, and the reminder must still fire in February."""
        rule = rules.Recurrence("monthly", by_monthday=31, hour=9)
        january = dt.datetime(2027, 1, 31, 12, tzinfo=dt.UTC)
        following = rules.next_occurrence(rule, after=january, zone=ZONE)
        assert local(following).month == 2
        assert local(following).day == 28

    def test_daily_intervals_are_honoured(self) -> None:
        rule = rules.Recurrence("daily", interval=3, hour=9)
        first = rules.next_occurrence(rule, after=NOW, zone=ZONE)
        second = rules.next_occurrence(rule, after=first, zone=ZONE)
        assert (local(second).date() - local(first).date()).days == 3


class TestItRefusesToGuess:
    """The behaviour the brief is most explicit about."""

    def test_no_time_at_all_is_a_task_rather_than_a_question(self) -> None:
        """This asserted the question, and the question was the bug.

        Refusing to invent a time was right. Concluding that there was
        therefore nothing to do with the request was not: an open task now
        starts asking by itself after a delay the person chose, so the time
        it was asking for is a thing they no longer need to supply.

        The recorded path had produced a plain timeless task all along, which
        is what made this two rules for one thing — and the typed rule was
        the one demanding information.
        """
        result = parse("Remind me to call the bank")

        assert result.action == "create_task"
        assert result.needs_clarification is False
        assert result.title == "Call the bank"
        # Still no deadline. The delay is when to speak, not a due date, and
        # writing one would be the invented fact this always refused.
        assert result.due_at is None

    def test_a_day_without_an_hour_asks_only_for_the_hour(self) -> None:
        result = parse("Remind me tomorrow to call the bank")
        assert result.needs_clarification
        assert result.title == "Call the bank"
        assert "time" in result.question.lower()

    def test_a_day_alone_does_not_become_the_title(self) -> None:
        """ "Remind me tomorrow" must not offer to remind you to "Tomorrow"."""
        result = parse("Remind me tomorrow")
        assert result.needs_clarification
        assert result.title == ""

    def test_a_time_with_no_subject_asks_what_about(self) -> None:
        result = parse("Remind me tomorrow at 10 AM")
        assert result.needs_clarification
        assert result.due_at is not None
        assert "about" in result.question.lower()

    def test_a_plain_instruction_is_a_task_now(self) -> None:
        """ "Send this message to Abhilash" is a thing to do.

        This asserted `unknown`, on the reasoning that it is a
        message-sending instruction rather than a reminder. Which was true of
        the sentence and false of the surface: message sending is
        `/v1/ai/route`, reached from the voice sheet, and this parser has
        only ever served the task box. A person typing that into a task box
        has described a task.

        The old answer told them their own sentence was not understood, and
        suggested they rephrase it as "remind me tomorrow at 10 AM to…".
        """
        result = parse("Send this message to Abhilash")

        assert result.action == "create_task"
        assert result.title == "Send this message to Abhilash"

    def test_a_question_is_still_left_alone(self) -> None:
        # What `unknown` is actually for now. A question is not a thing to
        # do, and the listing patterns cannot catch every phrasing.
        assert parse("Will Abhilash send it?").action == "unknown"

    def test_filler_is_still_left_alone(self) -> None:
        # A task called "ok" is not what anybody typing that wanted.
        assert parse("ok thanks").action == "unknown"


class TestManagingExistingReminders:
    def test_asking_for_todays_list(self) -> None:
        assert parse("What reminders do I have today?").action == "list_today"

    def test_asking_for_upcoming(self) -> None:
        assert parse("Show my upcoming reminders.").action == "list_upcoming"

    def test_cancelling_by_name(self) -> None:
        result = parse("Cancel my electricity bill reminder.")
        assert result.action == "cancel"
        # The phrase, with the scaffolding removed. Never an id: which row
        # this means is the service's decision, made against real titles.
        assert result.match_query == "electricity bill"

    def test_rescheduling_reads_the_new_time(self) -> None:
        result = parse("Move my meeting reminder to 5 PM.")
        assert result.action == "reschedule"
        assert result.match_query == "meeting"
        assert local(result.due_at).strftime("%H:%M") == "17:00"

    def test_rescheduling_to_another_day_works_too(self) -> None:
        result = parse("Move the electricity bill reminder to tomorrow at 9 AM")
        assert result.action == "reschedule"
        assert result.match_query == "electricity bill"
        assert local(result.due_at).strftime("%a %d %b %H:%M") == "Mon 21 Sep 09:00"

    def test_rescheduling_with_no_readable_time_asks(self) -> None:
        result = parse("Move my meeting reminder to later")
        assert result.action == "reschedule"
        assert result.needs_clarification

    def test_snoozing_reads_the_duration(self) -> None:
        result = parse("Snooze this reminder for 30 minutes.")
        assert result.action == "snooze"
        assert result.snooze_minutes == 30

    def test_snoozing_does_not_mistake_the_duration_for_the_name(self) -> None:
        """The bug this shape invites: searching for a reminder called "30
        minutes" and snoozing nothing."""
        result = parse("Snooze for 30 minutes")
        assert result.snooze_minutes == 30
        assert result.match_query == ""

    def test_snoozing_a_named_reminder_keeps_both_halves(self) -> None:
        result = parse("Snooze my electricity reminder for 15 minutes")
        assert result.match_query == "electricity"
        assert result.snooze_minutes == 15

    def test_snoozing_in_hours(self) -> None:
        assert parse("Snooze for 2 hours").snooze_minutes == 120

    def test_completing(self) -> None:
        result = parse("Mark my project reminder as done.")
        assert result.action == "complete"
        assert result.match_query == "project"

    def test_pausing_and_resuming(self) -> None:
        assert parse("Pause my standup reminder").action == "pause"
        assert parse("Resume my standup reminder").action == "resume"


class TestOpeningFiller:
    """People do not start sentences with the verb.

    Speech translation reproduces the opener faithfully — "Ah, remind
    me..." — and an earlier version anchored the reminder verb to the very
    start of the string, so a single unlisted word made the whole sentence
    unparseable and the user was told "could not work out what to remind you
    about" for a perfectly clear request.
    """

    @pytest.mark.parametrize(
        "text",
        [
            "Ah, remind me tomorrow at 9 AM to call the bank",
            "So remind me tomorrow at 9 AM to call the bank",
            "Umm, please remind me tomorrow at 9 AM to call the bank",
            "Well, remind me tomorrow at 9 AM to call the bank",
            "Hey can you remind me tomorrow at 9 AM to call the bank",
            "Right, set a reminder for tomorrow at 9 AM to call the bank",
        ],
    )
    def test_filler_before_the_verb_is_skipped(self, text: str) -> None:
        result = parse(text)
        assert result.action == "create", result.reason
        assert result.title == "Call the bank"
        assert local(result.due_at).strftime("%H:%M") == "09:00"

    def test_the_opener_does_not_end_up_in_the_title(self) -> None:
        result = parse("Ah, remind me tomorrow morning that there is a meeting at 10:30")
        # "tomorrow morning" sets the time; the 10:30 belongs to the meeting,
        # not to the reminder, and must survive into the title.
        assert result.title == "There is a meeting at 10:30"
        # NOW is a Sunday, so "tomorrow morning" is Monday at the daypart hour.
        assert local(result.due_at).strftime("%a %H:%M") == "Mon 09:00"

    def test_filler_does_not_turn_a_cancel_into_a_create(self) -> None:
        """The guard this nearly broke.

        The cancel branch only runs when the text is *not* a creation
        request, and the bare word "reminder" appears in both. Letting the
        lead match anywhere would make "cancel my ... reminder" look like a
        creation and silently stop cancelling working.
        """
        assert parse("Cancel my electricity bill reminder").action == "cancel"
        assert parse("Hey, cancel my electricity bill reminder").action == "cancel"
        assert parse("Mark my project reminder as done").action == "complete"


class TestTheRequestComingLast:
    """The subject first, the request after it.

    "I have a client meeting tomorrow at 11:15 AM. Will you remind me
    tomorrow?" is an ordinary way to ask, and an earlier version only knew
    the instruction-first form, so the whole sentence came back as `unknown`.
    ``core.intent`` carries both shapes for routing for the same reason.
    """

    def test_the_subject_said_first_becomes_the_title(self) -> None:
        result = parse("Buy milk. Remind me at 9 AM.")
        assert result.action == "create"
        assert result.title == "Buy milk"
        assert local(result.due_at).strftime("%H:%M") == "09:00"

    @pytest.mark.parametrize(
        "text",
        [
            "Buy milk. Remind me at 9 AM.",
            "Buy milk. Please remind me at 9 AM.",
            "Buy milk. Can you remind me at 9 AM?",
            "Buy milk. Will you remind me at 9 AM?",
            "Buy milk. Set a reminder for 9 AM.",
        ],
    )
    def test_each_way_of_asking(self, text: str) -> None:
        result = parse(text)
        assert result.title == "Buy milk", result.reason
        assert local(result.due_at).strftime("%H:%M") == "09:00"

    def test_a_clock_inside_the_subject_is_not_the_reminder_time(self) -> None:
        """The load-bearing distinction in this shape.

        "a client meeting tomorrow at 11:15 AM" says when the *meeting* is.
        The request — "remind me tomorrow" — carries a day and no hour, so
        the honest answer is to ask, not to assume the meeting's time is the
        one wanted. The 11:15 must survive into the title either way.
        """
        result = parse("I have a client meeting tomorrow at 11:15 AM. Will you remind me tomorrow?")
        assert result.action == "create"
        assert result.title == "I have a client meeting tomorrow at 11:15 AM"
        assert result.due_at is None
        assert result.needs_clarification
        assert "time" in result.question.lower()

    def test_a_repeat_asked_for_at_the_end(self) -> None:
        result = parse("Call mom. Can you remind me every Sunday at 7 PM?")
        assert result.title == "Call mom"
        assert result.recurrence is not None
        assert result.recurrence.describe() == "Every Sunday at 7:00 PM"

    def test_it_does_not_hijack_the_instruction_first_form(self) -> None:
        """Only consulted when the leading form found nothing, so a subject
        that trails the verb is still read as the subject."""
        result = parse("Remind me at 9 AM to call the bank")
        assert result.title == "Call the bank"

    def test_it_does_not_hijack_management(self) -> None:
        assert parse("Cancel my electricity bill reminder").action == "cancel"
        assert parse("Snooze for 30 minutes").action == "snooze"


class TestTimezones:
    def test_the_same_sentence_means_different_instants_in_different_zones(self) -> None:
        """The whole reason the zone travels with the request."""
        india = rules.parse("Remind me tomorrow at 10 AM to call", now=NOW, timezone="Asia/Kolkata")
        london = rules.parse(
            "Remind me tomorrow at 10 AM to call", now=NOW, timezone="Europe/London"
        )
        assert india.due_at != london.due_at

    def test_an_unknown_zone_degrades_rather_than_raising(self) -> None:
        """A client sending a zone we have never heard of gets a reminder at a
        defensible time, not a 500."""
        result = rules.parse(
            "Remind me tomorrow at 10 AM to call", now=NOW, timezone="Mars/Olympus_Mons"
        )
        assert result.due_at is not None

    def test_a_recurring_reminder_keeps_its_wall_clock_across_a_dst_change(self) -> None:
        """9 AM stays 9 AM on both sides of the boundary.

        London is the test rather than Kolkata precisely because India has no
        daylight saving — a naive "+168 hours" passes everywhere in IST and
        fails here, which is the bug this guards.
        """
        zone = rules.resolve_zone("Europe/London")
        rule = rules.Recurrence("weekly", by_weekday=(0,), hour=9)
        # The UK falls back on Sunday 25 October 2026, so this has to start
        # early enough that the *first* Monday is still on summer time and the
        # second is not. Straddling the boundary is the whole test: two
        # firings on the same side of it prove nothing.
        before = dt.datetime(2026, 10, 13, 12, tzinfo=dt.UTC)
        first = rules.next_occurrence(rule, after=before, zone=zone)
        second = rules.next_occurrence(rule, after=first, zone=zone)
        assert first.astimezone(zone).date().isoformat() == "2026-10-19"
        assert second.astimezone(zone).date().isoformat() == "2026-10-26"

        assert first.astimezone(zone).hour == 9
        assert second.astimezone(zone).hour == 9
        # The clocks moved, so these two 9 AMs are 169 hours apart in UTC.
        assert (second - first) != dt.timedelta(days=7)


class TestTitles:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("Remind me at 9 AM to call the bank", "Call the bank"),
            ("remind me at 9 am about the standup", "Standup"),
            ("Please remind me at 9 AM that I have to renew the pass", "Renew the pass"),
            ("Set a reminder for 9 AM to pay rent", "Pay rent"),
            ("Can you remind me at 9 AM to stretch please", "Stretch"),
        ],
    )
    def test_the_title_is_the_subject_and_nothing_else(self, text: str, expected: str) -> None:
        assert parse(text).title == expected

    def test_a_title_is_bounded(self) -> None:
        result = parse("Remind me at 9 AM to " + "x" * 500)
        assert len(result.title) <= rules.MAX_TITLE_LENGTH


class TestSpokenClockReadings:
    """How people actually say times out loud.

    Each of these was reported from a phone: a reminder that could not be
    saved, or one saved at the wrong hour with the time still sitting in its
    title.
    """

    def test_o_clock_is_part_of_the_time_not_the_title(self) -> None:
        """Matching the digit and stopping left the word behind, so
        "remind me at 5 o'clock" was titled "O'clock"."""
        result = parse("Remind me at 5 o'clock")

        assert local(result.due_at).hour == 17
        assert "clock" not in result.title.lower()

    def test_an_hour_beats_the_part_of_the_day_it_sits_in(self) -> None:
        """ "Tomorrow morning at 11" is eleven.

        The two used to be alternatives, so the `at` branch could not match
        with "morning" in the way, and the daypart won: 9 AM, with "at 11
        o'clock" left in the title.
        """
        result = parse("Remind me tomorrow morning at 11 o'clock")
        due = local(result.due_at)

        assert (due.hour, due.minute) == (11, 0)
        assert "11" not in result.title

    @pytest.mark.parametrize(
        ("said", "hour"),
        [
            ("tomorrow morning at 6", 6),
            ("tomorrow evening at 6", 18),
            ("tomorrow afternoon at 4", 16),
            ("tomorrow at 6 in the morning", 6),
            ("tomorrow at 7 in the evening", 19),
        ],
    )
    def test_the_part_of_the_day_says_which_half_of_the_clock(self, said: str, hour: int) -> None:
        """Better evidence than any default.

        A bare "at 6" is read as the evening, which is right when nothing
        else is said and wrong the moment somebody says "morning".
        """
        assert local(parse(f"Remind me {said}").due_at).hour == hour

    def test_a_part_of_the_day_alone_still_works(self) -> None:
        """The clock is optional; this is the case that always worked."""
        assert local(parse("Remind me tomorrow morning").due_at).hour == 9


class TestTheTimeSaidBeforeTheRequest:
    """ "I have a meeting with Rahul tomorrow at 11, remind me of that."

    The tail is "of that" — no time in it at all — so the only clock in the
    sentence is the one in the subject. This used to fail completely: the
    whole sentence became the title and the app asked "when should I remind
    you about 'I have a meeting with Rahul tomorrow at 11'?", quoting the
    answer back while asking for it.
    """

    @pytest.mark.parametrize(
        "said",
        [
            "I have a meeting with Rahul tomorrow morning at 11 o'clock, remind me of that.",
            "I have a meeting with Rahul tomorrow morning at 11, remind me of that.",
            "I have a meeting with Rahul tomorrow at 11 AM, remind me of that.",
        ],
    )
    def test_the_subject_supplies_the_time_when_the_request_gives_none(self, said: str) -> None:
        result = parse(said)
        due = local(result.due_at)

        assert result.action == "create"
        assert result.needs_clarification is False
        assert (due.hour, due.minute) == (11, 0)
        assert result.title == "I have a meeting with Rahul"

    def test_a_request_that_named_a_day_is_still_asked_about(self) -> None:
        """The line this fallback must not cross.

        "Remind me tomorrow" engaged with *when to be reminded* and gave
        half an answer. Taking the meeting's hour instead of asking for the
        other half would be assuming, and the 11:15 stays in the title
        because it belongs to the meeting.
        """
        result = parse("I have a client meeting tomorrow at 11:15 AM. Will you remind me tomorrow?")

        assert result.due_at is None
        assert result.needs_clarification is True
        assert "11:15" in result.title


class TestTheClockSaidAwayFromItsDate:
    """ "Remind me that tomorrow I have a meeting with Manoj at 11:00 AM."

    Both halves of the time are in the instruction, with the subject sitting
    between them. The reader used to reach only as far as a time sitting
    immediately after the date — "tomorrow at 11" — so it saw a bare
    "tomorrow", concluded there was no clock, and asked:

        What time should I remind you about "I have a meeting with Manoj at
        11:00 AM"?

    Quoting the hour back while asking for it, which is the same failure as
    ``TestTheTimeSaidBeforeTheRequest`` wearing different clothes. The reply
    is also useless: whatever the user types, the title keeps an hour that
    now contradicts it.
    """

    @pytest.mark.parametrize(
        "said",
        [
            "Remind me that tomorrow I have a meeting with Manoj at 11:00 AM.",
            "Remind me that tomorrow I have a meeting with Manoj at 11 AM",
            "Remind me tomorrow I have a meeting with Manoj at 11 o'clock in the morning",
        ],
    )
    def test_a_clock_further_along_the_sentence_is_still_the_time(self, said: str) -> None:
        result = parse(said)
        due = local(result.due_at)

        assert result.action == "create"
        assert result.needs_clarification is False
        assert (due.hour, due.minute) == (11, 0)
        # And the hour is gone from the title. Leaving it there is how a card
        # ends up named after the answer to the question it just asked.
        assert result.title == "I have a meeting with Manoj"

    def test_a_named_weekday_reads_the_same_way(self) -> None:
        result = parse("Remind me on Friday I have a review at 4 PM")
        due = local(result.due_at)

        assert due.weekday() == 4
        assert (due.hour, due.minute) == (16, 0)
        assert result.title == "I have a review"

    def test_a_bare_number_is_not_a_time(self) -> None:
        """The safety rail on the whole idea.

        Without the required "at"/"by"/"around", any digit in the sentence
        becomes a candidate hour, and a reminder quietly acquires a time
        nobody said. Asking is the correct outcome here.
        """
        result = parse("Remind me tomorrow, there are 5 people coming")

        assert result.due_at is None
        assert result.needs_clarification is True

    def test_a_day_with_no_hour_anywhere_is_still_asked_about(self) -> None:
        result = parse("Remind me tomorrow to call the bank")

        assert result.due_at is None
        assert result.needs_clarification is True
        assert result.title == "Call the bank"

    def test_the_search_never_crosses_into_the_subject(self) -> None:
        """The distinction this must not erode.

        Here the clock belongs to the *meeting*, in text said before the
        request, and the request named only a day. That speaker engaged with
        when to be reminded and answered half of it; taking the meeting's
        hour would be a guess. The scan is scoped to the instruction alone,
        which is what keeps this asking.
        """
        result = parse("I have a client meeting at 11:15, will you remind me tomorrow?")

        assert result.due_at is None
        assert result.needs_clarification is True


class TestDurationsSaidWithAfter:
    """ "Remind me today after 10 minutes that I have a call with a client."

    Only "in" was understood. "After" is ordinary English and the commoner
    phrasing in Indian English, and it read as no time at all — so the words
    stayed in the title, the card was called "After 10 minutes that I have a
    call with a client", and the app asked when to fire it.
    """

    @pytest.mark.parametrize(
        ("said", "minutes"),
        [
            ("Remind me after 10 minutes that I have a call with a client", 10),
            ("Remind me in 10 minutes that I have a call with a client", 10),
            ("Remind me after an hour to call the client", 60),
            ("Remind me after half an hour to check the build", 30),
        ],
    )
    def test_both_prepositions_read_the_same(self, said: str, minutes: int) -> None:
        result = parse(said)

        assert result.needs_clarification is False
        assert result.due_at == NOW + dt.timedelta(minutes=minutes)

    def test_the_day_word_does_not_survive_into_the_title(self) -> None:
        """ "today" is not part of the span the duration matched.

        The time came from "after 10 minutes", so that is what gets cut, and
        "today" was left stranded at the front of the title.
        """
        result = parse("Remind me today after 10 minutes that I have a call with a client.")

        assert result.due_at == NOW + dt.timedelta(minutes=10)
        assert result.title == "I have a call with a client"

    @pytest.mark.parametrize(
        ("said", "expected"),
        [
            ("Remind me in 10 minutes about todays standup", "Todays standup"),
            ("Remind me in 10 minutes about tomorrows release notes", "Tomorrows release notes"),
        ],
    )
    def test_a_title_that_genuinely_begins_with_a_day_word_keeps_it(
        self, said: str, expected: str
    ) -> None:
        """The line the stranding fix must not cross."""
        assert parse(said).title == expected

    def test_after_cannot_swallow_the_day_after_tomorrow(self) -> None:
        """ "day after tomorrow" contains "after" and is not a duration.

        What follows "after" has to be a number or "a"/"an"/"half an", and
        "tomorrow" is none of those — but it is worth a test, because the day
        this pattern is loosened is the day that stops being true.
        """
        due = local(parse("Remind me the day after tomorrow at 9 AM to call the bank").due_at)

        assert (due.hour, due.minute) == (9, 0)
        # NOW is Sunday 20 September; the day after tomorrow is the 22nd.
        assert due.date() == dt.date(2026, 9, 22)


class TestTheZoneTheOtherTestsAskIn:
    """A guard on the helper two suites now depend on.

    `a_zone_where_it_is_midday` exists because two tests asserted that a
    reminder due in an hour was due *today*, which stopped being true in the
    last hour of the day. They failed during a run that crossed midnight and
    looked exactly like a regression, in the middle of verifying something
    else.

    The helper's arithmetic is four lines and one of them inverts a sign, so
    it is worth checking against the clock it was written to survive — every
    hour of it, since the only hours it could plausibly get wrong are the ones
    a developer is least likely to be awake for.
    """

    @pytest.mark.parametrize("hour", range(24))
    def test_every_hour_of_the_day_maps_to_an_afternoon(self, hour: int) -> None:
        from zoneinfo import ZoneInfo

        moment = dt.datetime(2026, 9, 20, hour, 30, tzinfo=dt.UTC)
        there = moment.astimezone(ZoneInfo(a_zone_where_it_is_midday(moment)))

        # Comfortably inside the day at both ends: an hour from now is still
        # today, and so is five minutes ago.
        assert 10 <= there.hour <= 14
        assert there.date() == (moment + dt.timedelta(hours=1)).astimezone(there.tzinfo).date()

    def test_some_of_these_names_contain_a_plus(self) -> None:
        """Which is why callers must not interpolate them into a URL.

        A query string decodes `+` as a space, so `?timezone=Etc/GMT+1`
        arrives as `Etc/GMT 1`, fails to resolve, and the endpoint falls back
        to the account's own zone — indistinguishable from the server
        ignoring the parameter. It cost a test failure the same day the
        helper was written, and only for the eleven hours of the day when the
        computed offset comes out positive, which is how the first run
        missed it.

        Anchored here because the rule ("always pass it through `params=`")
        is only obviously necessary once you know the names look like this.
        """
        names = {
            a_zone_where_it_is_midday(dt.datetime(2026, 9, 20, hour, tzinfo=dt.UTC))
            for hour in range(24)
        }

        assert any("+" in name for name in names)

    def test_it_names_a_zone_the_server_will_accept(self) -> None:
        # The string goes out as a query parameter and is resolved by the same
        # code every client's timezone goes through. A name Python knows and
        # the endpoint rejects would make the tests fail for a new reason.
        zone = a_zone_where_it_is_midday(NOW)

        assert rules.resolve_zone(zone) is not None

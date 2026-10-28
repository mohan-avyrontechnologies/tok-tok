"""A task says itself out loud.

## What was missing

The product's headline promise is that it tells you things: leave the house
and hear "you have a task: bring groceries". It could not say a word. Every
path capable of speech was reachable only by a chat message — the line
builder, the channel choice, the data-only push that wakes the native
speaker, all of it inside `push_message`.

So the gap was not a missing feature so much as a missing *home* for one. The
three pieces are now shared, and these pin the decisions that have cost the
most each time they were got wrong.
"""

from __future__ import annotations

import pytest

from toktok.core.announcements import SPOKEN_TASK_LIMIT, spoken_alert_line
from toktok_worker.tasks.spoken import CHIME_CHANNEL, SPEAK_TTL_SECONDS, channel_for

#: The ordinary task channel, as the sweep names it.
OBLIGATION_CHANNEL = "obligations-v1"


class TestWhatAPhoneSays:
    def test_a_task_names_itself_as_one(self) -> None:
        # The prefix is not decoration. The words are somebody's own phrasing
        # and can be anything — "bring groceries", a name, a fragment — and
        # without "you have a task" a phone simply says it, and the person has
        # to work out why their pocket is talking.
        assert spoken_alert_line(what="bring groceries") == "You have a task: bring groceries"

    def test_a_reminder_is_not_called_a_task(self) -> None:
        assert spoken_alert_line(what="call the bank", kind="reminder") == "Reminder: call the bank"

    def test_it_speaks_the_language_the_reader_chose(self) -> None:
        # Their language, not the language the task was recorded in. A task
        # captured from Telugu speech still reads out in English to somebody
        # who reads the app in English — the rule the message path follows.
        assert spoken_alert_line(what="x", language="te-IN").startswith("మీకు ఒక పని ఉంది")
        assert spoken_alert_line(what="x", language="hi-IN").startswith("आपके लिए एक काम है")

    def test_the_words_are_never_edited(self) -> None:
        # A task is what somebody said. Tidying it is how a quote becomes a
        # paraphrase, and this sentence is read aloud as evidence of what was
        # agreed.
        said = "ఒక థమ్స్ అప్ తీసుకోరావాలి"
        assert said in spoken_alert_line(what=said, language="te-IN")

    def test_waiting_on_somebody_reads_differently(self) -> None:
        # The same row reaches two people for opposite reasons: one is being
        # asked to act, the other told it is late. A single sentence for both
        # would tell the person waiting that they have a task.
        assert (
            spoken_alert_line(what="send the deck", kind="waiting", who="Hari")
            == "Hari has not replied about: send the deck"
        )

    def test_and_names_nobody_when_there_is_nobody_to_name(self) -> None:
        assert spoken_alert_line(what="send the deck", kind="waiting") == (
            "Still waiting on: send the deck"
        )

    def test_a_deadline_coming_up_is_not_a_silence(self) -> None:
        """Three sentences for the person waiting, not one.

        "Hari has not replied about: send the deck" was said for every nudge
        that reached the person who was owed something, which was right while
        a silence was the only thing they ever heard about. They now hear
        two hours before a deadline and again when it passes, and that line
        is wrong about both: the first has nothing to reply to, and the
        second is about work that is late rather than an answer that never
        came.
        """
        assert (
            spoken_alert_line(what="send the deck", kind="waiting_due", who="Hari")
            == "Hari has this due soon: send the deck"
        )
        assert (
            spoken_alert_line(what="send the deck", kind="waiting_late", who="Hari")
            == "Hari has not done this yet: send the deck"
        )

    @pytest.mark.parametrize("kind", ["waiting", "waiting_due", "waiting_late"])
    @pytest.mark.parametrize("language", ["en-IN", "hi-IN", "te-IN"])
    def test_every_language_has_all_three(self, kind: str, language: str) -> None:
        """A missing key falls back to "You have a task", which would tell the
        person waiting that somebody else's work is theirs."""
        line = spoken_alert_line(what="send the deck", kind=kind, who="Hari", language=language)

        assert "Hari" in line
        assert line != spoken_alert_line(
            what="send the deck", kind="task", who="Hari", language=language
        )

    @pytest.mark.parametrize("kind", ["waiting_due", "waiting_late"])
    def test_with_nobody_to_name_all_three_fall_back_together(self, kind: str) -> None:
        assert spoken_alert_line(what="send the deck", kind=kind) == (
            "Still waiting on: send the deck"
        )

    def test_nothing_to_say_says_nothing(self) -> None:
        # "You have a task:" followed by silence is worse than silence, and
        # the caller checks for the empty string rather than this function
        # inventing a word.
        assert spoken_alert_line(what="   ") == ""
        assert spoken_alert_line(what="") == ""

    def test_a_paragraph_is_capped(self) -> None:
        # The whole string is read out. A task can be a paragraph, and fifteen
        # seconds of a phone talking from a pocket is already the limit of
        # what anybody listens to — the notification beside it carries the
        # rest.
        line = spoken_alert_line(what="x " * 400)
        assert len(line) < SPOKEN_TASK_LIMIT + 40

    def test_whitespace_is_collapsed(self) -> None:
        # Not an edit of the words: a transcript can carry newlines, and a
        # speech engine reads them as pauses in the middle of a sentence.
        assert spoken_alert_line(what="bring\n\n  groceries") == "You have a task: bring groceries"

    @pytest.mark.parametrize("language", [None, "", "xx-YY", "fr"])
    def test_an_unknown_language_still_speaks(self, language: str | None) -> None:
        # This is the last step before a notification goes out. Raising here
        # means no notification at all, which is strictly worse than one in
        # the wrong language.
        assert spoken_alert_line(what="bring groceries", language=language)

    def test_an_unknown_kind_is_treated_as_a_task(self) -> None:
        assert spoken_alert_line(what="x", kind="something-new").startswith("You have a task")


class TestWhichChannelCarriesTheSound:
    def test_a_speaking_phone_gets_the_chime(self) -> None:
        # Otherwise the words arrive twice: once from the channel's own audio
        # and once from the voice. Two different voices saying the same thing
        # is the bug this split exists to prevent.
        assert channel_for(speaks=True, audible_channel=OBLIGATION_CHANNEL) == CHIME_CHANNEL

    def test_a_phone_that_cannot_speak_keeps_an_audible_channel(self) -> None:
        # And never a silent one. "An announcement is silent by default" is
        # the invariant three separate bugs broke, each invisibly.
        assert channel_for(speaks=False, audible_channel=OBLIGATION_CHANNEL) == (OBLIGATION_CHANNEL)

    def test_the_chime_is_not_the_silent_channel(self) -> None:
        assert CHIME_CHANNEL != "announce-silent-v1"

    def test_the_spoken_push_expires(self) -> None:
        # A deferred speak push arriving four minutes late has the phone
        # announce something already dealt with, which is worse than not
        # announcing it.
        assert 0 < SPEAK_TTL_SECONDS <= 120


class TestWhenATaskIsNotSpoken:
    """Two cases, and the second is a judgement worth recording."""

    def test_an_insistent_task_keeps_its_alarm(self) -> None:
        """Important and medical tasks arrive as sixty seconds of alarm.

        That alarm *is* their audibility — it is what wakes somebody at three
        in the morning about medication. Speaking over it is noise; ducking it
        to speak trades a guarantee for a sentence. So the loud ones keep the
        alarm and the ordinary ones get the voice, which is also the split
        that matches what each is for.

        Checked at the source rather than through the worker, because the rule
        is the comparison itself: a nudge is spoken only on the ordinary
        channel.
        """
        from pathlib import Path

        worker = (
            Path(__file__).resolve().parents[3]
            / "services"
            / "worker"
            / "toktok_worker"
            / "tasks"
            / "obligations.py"
        ).read_text(encoding="utf-8")
        assert "channel == OBLIGATION_CHANNEL" in worker

    def test_the_persons_switch_is_honoured(self) -> None:
        """One switch for the whole product, not one per feature.

        Somebody who turned spoken announcements off did not turn them off
        for messages only, and the preference is resolved by the sweep for
        every recipient in the same query as the rest — so the delivery half
        has it already and cannot forget to ask.
        """
        from toktok.modules.obligations.engine import Nudge, Prefs

        assert Prefs.__dataclass_fields__["announce_enabled"].default is True
        assert Nudge.__dataclass_fields__["speak_aloud"].default is True
        assert "language" in Nudge.__dataclass_fields__

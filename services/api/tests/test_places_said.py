"""Telling apart the places one sentence names.

Reported: "When I'm going back home, remind me to meet my friend Rahul near
Aminpur" did not resolve Aminpur, in Hyderabad, where the speaker was. Two
separate faults produced that, and this file is about the second one — the
sentence was never read for a place at all. `REMINDER_SCHEMA` had no field
for one and the rule parser had no pattern for one, so "near Aminpur" was
either swallowed into the title or dropped, and the only question the parse
could think to ask was what time to use.

The first fault is in `test_place_search_uses_where_you_are.py`: the current
position was never passed to the geocoder, so even a correctly-read
"Aminpur" was looked up with no idea which Aminpur.

## The distinction being asserted

Three places are implied by that sentence and only one is where the reminder
fires. Aminpur is the meeting place. Home is a destination, and a fence there
would go off in the kitchen. The speaker's own position in Hyderabad is named
nowhere and is not a candidate for anything — it is how "Aminpur" is
*resolved*, never what it resolves to.
"""

from __future__ import annotations

import pytest

from toktok.core.places_said import points_at_a_saved_place, read_places

#: The sentence from the report, as the recogniser renders it.
REPORTED = "When I'm going back home, remind me to meet my friend Rahul near Aminpur"


class TestTheReportedSentence:
    def test_the_meeting_place_is_the_one_that_fires(self) -> None:
        said = read_places(REPORTED)

        assert said.meeting_place == "Aminpur"
        assert said.fires_at == "Aminpur"

    def test_the_journey_is_kept_and_not_confused_for_it(self) -> None:
        """Home is where they are going, not where to remind them.

        A fence on home would go off in the kitchen about somebody fifteen
        kilometres away, which is the failure being fixed.
        """
        said = read_places(REPORTED)

        assert said.heading_to == "home"
        assert said.meeting_place != said.heading_to

    def test_both_phrases_can_be_cut_from_the_title(self) -> None:
        # Otherwise the card reads "meet my friend Rahul near Aminpur when
        # I'm going back home", which is the sentence, not a title.
        said = read_places(REPORTED)

        assert said.meeting_span is not None
        assert said.journey_span is not None
        start, end = said.meeting_span
        assert REPORTED[start:end] == "near Aminpur"


class TestWhichPlaceFires:
    @pytest.mark.parametrize(
        ("sentence", "fires_at"),
        [
            ("remind me to meet Rahul near Aminpur", "Aminpur"),
            ("remind me near High-Tech City to call the bank", "High-Tech City"),
            ("remind me to buy milk close to Manikonda", "Manikonda"),
            ("remind me outside the office to post the letter", "the office"),
            ("remind me at Kondapur to collect the parcel", "Kondapur"),
        ],
    )
    def test_a_named_place_wins(self, sentence: str, fires_at: str) -> None:
        assert read_places(sentence).fires_at == fires_at

    def test_a_journey_alone_fires_at_its_destination(self) -> None:
        """ "Remind me when I get home to take the tablets."

        Arriving home *is* the moment here — there is no other place in the
        sentence — so the destination is the trigger. The only case where it
        is.
        """
        said = read_places("remind me when I get home to take the tablets")

        assert said.meeting_place == ""
        assert said.heading_to == "home"
        assert said.fires_at == "home"

    def test_the_destination_does_not_become_the_meeting_place(self) -> None:
        # "on the way to the office" states where they are going. Offering
        # "the office" as the place to be reminded at would be the same
        # confusion as the reported bug, one clause along.
        said = read_places("remind me to collect the keys near Gachibowli on the way to the office")

        assert said.heading_to == "the office"
        assert said.meeting_place == "Gachibowli"
        assert said.fires_at == "Gachibowli"

    @pytest.mark.parametrize(
        "clause",
        [
            "when I'm going back home",
            "when I am heading home",
            "on my way home",
            "on the way back home",
            "while driving home",
            "when I reach home",
            "once I get to home",
        ],
    )
    def test_the_ways_people_say_a_journey(self, clause: str) -> None:
        said = read_places(f"{clause}, remind me to meet Rahul near Aminpur")

        assert said.heading_to == "home"
        assert said.fires_at == "Aminpur"


class TestWhatIsNotAPlace:
    @pytest.mark.parametrize(
        "sentence",
        [
            "remind me at 6 to call Rahul",
            "remind me at 6 PM to call Rahul",
            "remind me at noon to call Rahul",
            "remind me at midnight to call Rahul",
            "remind me at half past four to call Rahul",
            "remind me tomorrow at 10 AM to call Rahul",
            "remind me at least once to call Rahul",
        ],
    )
    def test_a_time_is_never_read_as_a_place(self, sentence: str) -> None:
        """The whole difficulty with "at".

        A place read out of a time is a reminder waiting at a fence nobody
        will ever cross — silent, and indistinguishable from a broken
        feature. So "at" is only spatial when a capitalised name follows it,
        which a time never is.
        """
        assert read_places(sentence).names_somewhere is False

    def test_a_deadline_is_not_a_place(self) -> None:
        # "by" is deliberately not in the spatial list: "by Friday" is far
        # more common than "by the station" and the first is a deadline.
        assert read_places("remind me to send it by Friday").names_somewhere is False

    def test_nothing_said_is_nothing_found(self) -> None:
        assert read_places("").names_somewhere is False
        assert read_places("remind me to call Rahul").names_somewhere is False


class TestNamesThatAreNotGeocodingQuestions:
    @pytest.mark.parametrize("name", ["home", "Home", "my home", "my house", "the house"])
    def test_home_points_at_a_saved_place(self, name: str) -> None:
        """Sent to a geocoder, "home" comes back with a town in Michigan.

        The right answer is on this person's own places list, and when they
        have not saved one the honest move is to ask — which is the caller's
        job, and this is what tells it to.
        """
        assert points_at_a_saved_place(name) == "home"

    @pytest.mark.parametrize("name", ["the office", "my office", "work"])
    def test_the_office_too(self, name: str) -> None:
        assert points_at_a_saved_place(name) == "office"

    @pytest.mark.parametrize("name", ["Aminpur", "High-Tech City", "Manikonda"])
    def test_a_locality_is_geocoded(self, name: str) -> None:
        assert points_at_a_saved_place(name) is None

    def test_nothing_is_nothing(self) -> None:
        assert points_at_a_saved_place("") is None


class TestTheSpeakersOwnPositionIsNeverAPlace:
    def test_there_is_no_way_to_ask_for_it(self) -> None:
        """The structural guarantee, asserted rather than trusted.

        The reported bug was described as the app confusing where somebody
        *is* with where they said to remind them. Nothing in this module
        takes a coordinate, so there is no path by which the speaker's
        position can become the answer — it is the context for the search and
        only that.
        """
        import inspect

        from toktok.core import places_said

        source = inspect.getsource(places_said)
        for forbidden in ("latitude", "longitude", "current_fix", "Fix"):
            assert forbidden not in source, forbidden

"""Turning a place somebody said into a place a fence can watch.

"Meet Hari at Manikonda" had no answer at all before this: nothing could turn
a name into a coordinate, so a task naming somewhere unsaved could never
fire. The rules below are the agreed shape of the feature, and the ones worth
testing are the three that reverse an obvious design.

`said_key` gets the most attention because it decides whether somebody is
asked a second time about a place they have already confirmed — too strict
and the confirmation is not "once", too loose and a task is attached to the
wrong fence.
"""

from __future__ import annotations

import pytest

from toktok.core.named_places import (
    FENCE_LIMIT,
    LOCALITY_RADIUS_M,
    MENTIONED,
    PROMOTE_AT,
    SAVED,
    Candidate,
    describe,
    said_key,
    should_promote,
    usable,
)


class TestMatchingTheSameNameTwice:
    @pytest.mark.parametrize(
        ("left", "right"),
        [
            ("Manikonda", "manikonda"),
            ("Manikonda", "  Manikonda  "),
            ("Manikonda", "Manikonda."),
            ("Manikonda", "MANIKONDA"),
            # The accents a transliteration adds. The same word, two
            # keyboards.
            ("Manikoṇḍa", "Manikonda"),
            ("Hitech City", "hitech  city"),
        ],
    )
    def test_the_ordinary_variation_in_how_a_name_arrives(self, left: str, right: str) -> None:
        # Each of these must count as a place already confirmed, or the "ask
        # once" promise is not kept.
        assert said_key(left) == said_key(right)

    @pytest.mark.parametrize(
        ("left", "right"),
        [
            ("Manikonda", "Manikonda Road"),
            ("Gachibowli", "Gachibowli X Roads"),
            ("Kondapur", "Kondapur Village"),
        ],
    )
    def test_names_that_are_genuinely_different_places(self, left: str, right: str) -> None:
        """The limit on how clever this is allowed to be.

        Stemming these together would silently attach a task to the wrong
        fence, which is worse than one extra confirmation — a reminder that
        fires in the wrong place is indistinguishable from a broken feature.
        """
        assert said_key(left) != said_key(right)

    @pytest.mark.parametrize("text", ["", None, "   ", "...", "123", "₹"])
    def test_something_with_no_letters_is_not_a_place_name(self, text: str | None) -> None:
        # The caller reads "" as "there is no place here", so a stray
        # punctuation mark must not become a key that matches another stray
        # punctuation mark.
        assert said_key(text) == ""


class TestWhenAMentionedPlaceBecomesASavedOne:
    def test_the_second_mention_promotes_it(self) -> None:
        # Twice is evidence that this is a place the person actually goes;
        # once is a coincidence. Called with the count *before* this use.
        assert should_promote(0) is False
        assert should_promote(1) is True

    def test_the_threshold_is_the_one_the_module_states(self) -> None:
        assert PROMOTE_AT == 2

    def test_a_mentioned_place_is_not_a_saved_one(self) -> None:
        # Asserted because the whole point is that Manikonda does not appear
        # in the Places screen beside home and office, and that screen
        # filters on exactly this.
        assert MENTIONED != SAVED


class TestWhatIsWorthPuttingAFenceAround:
    @pytest.mark.parametrize("kind", ["country", "state", "region", "administrative"])
    def test_an_answer_too_broad_to_arrive_at_is_refused(self, kind: str) -> None:
        """A fence around a state would never fire, and nobody could see why.

        This is the failure mode of a geocoder that cannot find a locality
        and falls back to the region containing it: an 800 m circle at the
        centroid of Telangana. Worse than no answer, because it looks like
        one.
        """
        assert usable(Candidate("Telangana", 17.1, 79.0, kind=kind)) is False

    @pytest.mark.parametrize("kind", ["suburb", "neighbourhood", "village", "city", "unknown"])
    def test_somewhere_a_person_can_arrive_at_is_kept(self, kind: str) -> None:
        # "unknown" is kept on purpose: a geocoder that did not say what kind
        # of thing it found is not evidence that the thing is too broad.
        assert usable(Candidate("Manikonda", 17.39, 78.38, kind=kind)) is True

    def test_a_candidate_outside_the_world_is_refused_outright(self) -> None:
        # Not filtered later — refused at construction, so a bad coordinate
        # cannot reach the database and fail a check constraint there.
        with pytest.raises(ValueError):
            Candidate("Nowhere", 91.0, 0.0)
        with pytest.raises(ValueError):
            Candidate("Nowhere", 0.0, 181.0)


class TestTheWordsAndTheLimits:
    def test_a_place_trigger_never_promises_punctuality(self) -> None:
        """The accuracy promise, in one place.

        Android's geofencing delivered the same crossing twice, 52 seconds
        apart, on the test device. "Near" is a sentence a fence that fires a
        minute late still honours. "As you pass" is not, and must not be
        offered.
        """
        wording = describe("Manikonda")

        assert "near" in wording
        for promise in ("exactly", "as you pass", "the moment"):
            assert promise not in wording

    def test_leaving_reads_as_leaving(self) -> None:
        assert describe("Home", crossing="leave") == "when you leave Home"

    def test_a_locality_gets_a_wider_fence_than_a_doorway(self) -> None:
        # A geocoder returns one point for a neighbourhood. A 150 m fence
        # around that point would miss somebody plainly there.
        assert LOCALITY_RADIUS_M > 150
        # And still inside the radius the table allows.
        assert LOCALITY_RADIUS_M <= 2000

    def test_the_fence_budget_stays_under_the_platform_ceiling(self) -> None:
        """Android allows 100 per app, and crossing it is not graceful.

        The registration call fails outright, so a person with a hundred and
        one tasks would find place reminders silently stopped working — and
        nothing in a bug report would say why.
        """
        assert FENCE_LIMIT < 100

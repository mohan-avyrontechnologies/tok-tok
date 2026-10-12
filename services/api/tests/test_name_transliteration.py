"""Matching a name heard in one script against a contact row written in another.

The recogniser now answers in the language spoken, which is what the product
wanted and which handed the resolver a problem it had never really had: a
name in Telugu or Devanagari script, to be compared against a contact list
written in Latin.

The resolver can romanise — ``latinise``, via ``unidecode`` — and does it
badly enough to lose the match outright. Measured:

    latinise("అభిలాష్") -> 'abh l ss' -> metaphone ABHLS
             "Abhilash" ->              metaphone ABHLX    no match
    latinise("अभिलाश")  -> 'abh l sh' -> metaphone ABHLX    matches

Vowels dropped, one word fragmented into three, and ష rendered "ss" where
Devanagari's ष gives "sh". Telugu loses and Hindi survives, which is the
kind of asymmetry nobody would ever guess at from the symptom: the app says
"no match found" for a name sitting in its own contact list.

So the extraction model is asked for a Latin spelling alongside the spoken
one, and the resolver scores that instead of its own. These tests pin the
numbers that were measured against the real model, and — more importantly —
the rules about when the model's spelling is *not* allowed to count.
"""

from __future__ import annotations

import pytest

from toktok.core.resolver import (
    AUTO_SEND_CONFIDENCE,
    MIN_CONFIDENCE,
    Candidate,
    resolve,
    resolve_all,
    score_candidate,
)


def contact(name: str, **kwargs: object) -> Candidate:
    return Candidate(target_id="u1", target_type="user", display_name=name, **kwargs)  # type: ignore[arg-type]


#: Transcript, the model's romanisation, and the contact it should reach.
#: Every one of these came back from the real model on the real schema.
MEASURED = [
    ("అభిలాష్", "Abhilash", "Abhilash"),
    ("अभिलाष", "Abhilash", "Abhilash"),
    ("श्रीधर", "Sridhar", "Sridhar"),
    ("ఉదయ్", "Uday", "Uday"),
]

#: The three that scored under the floor, with what they scored. Unreachable:
#: the app said "no match found" for a name in its own contact list.
#:
#: "ఉదయ్" is deliberately not here. It scored 0.740 — over the floor and
#: under auto-send, so it resolved but cost a tap every single time. Two
#: different injuries, and lumping them together would overstate one and
#: hide the other.
WAS_UNREACHABLE = [
    ("అభిలాష్", "Abhilash", 0.170),
    ("अभिलाष", "Abhilash", 0.170),
    ("श्रीधर", "Sridhar", 0.053),
]


class TestANameHeardInAnotherScript:
    @pytest.mark.parametrize(("spoken", "name", "measured"), WAS_UNREACHABLE)
    def test_was_unmatchable_without_the_romanisation(
        self, spoken: str, name: str, measured: float
    ) -> None:
        # The bug, stated as a test, with the number that was measured.
        scored = score_candidate(spoken, contact(name))
        assert scored.confidence == pytest.approx(measured, abs=0.01)
        assert scored.confidence < MIN_CONFIDENCE

    def test_or_cost_a_tap_every_time_at_best(self) -> None:
        # The quieter half of the same failure: resolvable, never confident,
        # so a name the app knew perfectly well still stopped to ask.
        scored = score_candidate("ఉదయ్", contact("Uday"))
        assert MIN_CONFIDENCE <= scored.confidence < AUTO_SEND_CONFIDENCE

    @pytest.mark.parametrize(("spoken", "romanised", "name"), MEASURED)
    def test_sends_without_asking_with_it(self, spoken: str, romanised: str, name: str) -> None:
        scored = score_candidate(spoken, contact(name), romanised=romanised)
        assert scored.confidence >= AUTO_SEND_CONFIDENCE

    def test_a_latin_name_is_unaffected(self) -> None:
        # Nothing about the common case may move. A model that repeats the
        # name unchanged, as the schema asks it to, must score identically to
        # no romanisation at all.
        plain = score_candidate("Abhilash", contact("Abhilash"))
        repeated = score_candidate("Abhilash", contact("Abhilash"), romanised="Abhilash")
        assert repeated.confidence == plain.confidence

    def test_a_part_of_a_name_still_matches_the_whole(self) -> None:
        # The phonetic path romanises too, so threading the model's spelling
        # through it must not cost the "Sharma" matches "Priya Sharma"
        # behaviour that path exists for.
        scored = score_candidate("శర్మ", contact("Priya Sharma"), romanised="Sharma")
        assert scored.confidence >= MIN_CONFIDENCE


class TestWhatTheModelsSpellingIsNotAllowedToDo:
    def test_does_not_count_as_an_exact_match(self) -> None:
        """`exact` is the one signal that cannot be wrong, and this can.

        A model's spelling of a name is evidence about a name, not the name
        as typed. Letting it reach the 1.00 ceiling would make a confident
        misroute out of a confident hallucination — so it feeds romanisation
        only, where `cross_script` already caps it below `exact` for exactly
        this reason.
        """
        scored = score_candidate("అభిలాష్", contact("Abhilash"), romanised="Abhilash")
        assert scored.signals["exact"] < 1.0

    def test_cannot_invent_a_match_for_a_different_name(self) -> None:
        # The failure mode worth fearing: a transliteration that drifts
        # toward a name in the contact list rather than the one spoken. The
        # schema tells the model not to, and the score has to stay low when
        # it does it anyway.
        scored = score_candidate("ప్రియా", contact("Abhilash"), romanised="Priya")
        assert scored.confidence < MIN_CONFIDENCE

    def test_an_empty_spelling_falls_back_rather_than_matching_nothing(self) -> None:
        # A model that declined to answer must leave the old behaviour
        # standing, not compare the name against "".
        declined = score_candidate("Abhilash", contact("Abhilash"), romanised="")
        assert declined.confidence == score_candidate("Abhilash", contact("Abhilash")).confidence


class TestTheListsHaveToLineUp:
    def test_uses_each_romanisation_against_its_own_name(self) -> None:
        people = [
            contact("Abhilash"),
            Candidate(target_id="u2", target_type="user", display_name="Sridhar"),
        ]
        results = resolve_all(["అభిలాష్", "श्रीधर"], people, romanised=["Abhilash", "Sridhar"])

        assert [r.decision for r in results] == ["confident", "confident"]
        assert results[0].best is not None
        assert results[0].best.candidate.display_name == "Abhilash"
        assert results[1].best is not None
        assert results[1].best.candidate.display_name == "Sridhar"

    def test_discards_the_whole_list_when_the_count_disagrees(self) -> None:
        """Positional data of the wrong length is worse than none.

        Three spellings for four names means every spelling after the gap is
        scored against the wrong name — a misroute assembled out of two
        correct answers, and the hardest kind to read back from an audit
        record. So the list is dropped entirely and each name falls back to
        the resolver's own transliteration.
        """
        people = [contact("Abhilash")]
        results = resolve_all(["అభిలాష్", "श्रीधर"], people, romanised=["Abhilash"])

        # Back to the pre-existing behaviour: unmatchable, not mismatched.
        assert results[0].decision != "confident"

    def test_no_romanisation_behaves_exactly_as_before(self) -> None:
        people = [contact("Abhilash")]
        with_none = resolve_all(["Abhilash"], people)
        with_empty = resolve_all(["Abhilash"], people, romanised=None)
        assert with_none[0].decision == with_empty[0].decision == "confident"

    def test_one_name_at_a_time_takes_it_too(self) -> None:
        assert resolve("అభిలాష్", [contact("Abhilash")], romanised="Abhilash").decision == (
            "confident"
        )


class TestTheRecogniserIsStillTheLimit:
    def test_a_syllable_the_recogniser_dropped_is_not_recoverable(self) -> None:
        """Honest about what this does not fix.

        "Rugvailabs" was spoken and the recogniser heard "రుగ్వేలాబ్" —
        Rugvelab. The transliteration of what it heard is faithful; what it
        heard was wrong, and no romanisation puts a missing syllable back.
        Measured at 0.283 against the contact, which is correctly below the
        floor: the right answer here is to ask, not to guess.
        """
        scored = score_candidate("రుగ్వేలాబ్", contact("Rugvailabs"), romanised="Rugvelab")
        assert scored.confidence < MIN_CONFIDENCE

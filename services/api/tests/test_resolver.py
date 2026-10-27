"""The recipient resolver, and a measured accuracy figure.

No fixtures, no database, no network — the resolver is pure, which is what
makes the accuracy below a real number rather than an impression.

The evaluation set is deliberately unkind. It includes the cases this product
will actually meet: a Telugu speaker saying a Latin-stored name, a nickname,
a respectful suffix, a half-heard name, and two people who share one. Every
entry says what *should* happen, including the ones where the right answer is
"ask, do not guess".
"""

from __future__ import annotations

import pytest

from toktok.core.resolver import (
    AUTO_SEND_CONFIDENCE,
    Candidate,
    latinise,
    normalise,
    phonetic_key,
    resolve,
    resolve_all,
    score_candidate,
    token_containment,
    trigram_similarity,
)


def person(target_id: str, name: str, *variants: str, prior: float = 0.0) -> Candidate:
    return Candidate(
        target_id=target_id,
        target_type="user",
        display_name=name,
        name_variants=tuple(variants),
        prior=prior,
    )


def group(target_id: str, name: str, *variants: str) -> Candidate:
    return Candidate(
        target_id=target_id,
        target_type="group",
        display_name=name,
        name_variants=tuple(variants),
    )


# A small, plausible address book.
ABHILASH = person("u-abhilash", "Abhilash", "Abhi", "అభిలాష్", prior=0.9)
UDAY = person("u-uday", "Uday", "ఉదయ్", prior=0.6)
PRIYA = person("u-priya", "Priya Sharma", "Priya", prior=0.4)
RAVI = person("u-ravi", "Ravi Kumar", "Ravi", prior=0.2)
MEERA = person("u-meera", "Meera", prior=0.1)
DEVELOPERS = group("g-devs", "Developers", "Dev team")

BOOK = [ABHILASH, UDAY, PRIYA, RAVI, MEERA, DEVELOPERS]


class TestTextShaping:
    def test_normalise_strips_honorifics(self) -> None:
        """'Abhilash garu' and 'Uday ji' are the same people as without."""
        assert normalise("Abhilash garu") == "abhilash"
        assert normalise("Uday ji") == "uday"
        assert normalise("Dr. Priya Sharma") == "priya sharma"

    def test_latinise_bridges_scripts(self) -> None:
        """Different characters, consistent Latin form — which is all a
        comparison needs."""
        assert latinise("ఉదయ్") == latinise("ఉదయ్")
        assert latinise("Uday").startswith("uday")
        # Telugu and Devanagari spellings of one name agree with each other.
        assert latinise("అభిలాష్") == latinise("अभिलाष")

    def test_phonetic_key_survives_transliteration(self) -> None:
        assert phonetic_key("ఉదయ్") == phonetic_key("Uday")

    def test_token_containment_matches_part_of_a_name(self) -> None:
        """People refer to each other by a part of a name, in both
        directions."""
        assert token_containment("Sharma", "Priya Sharma") == 1.0
        assert token_containment("Abhilash Reddy", "Abhilash") == 1.0
        assert token_containment("Ravi", "Ravi Kumar") == 1.0
        assert token_containment("Zainab", "Priya Sharma") == 0.0

    def test_trigram_similarity_is_symmetric_and_bounded(self) -> None:
        assert trigram_similarity("abhilash", "abhilash") == 1.0
        assert trigram_similarity("abhilash", "") == 0.0
        assert trigram_similarity("abhi", "abhilash") == trigram_similarity("abhilash", "abhi")


class TestScoring:
    def test_an_exact_name_scores_near_the_top(self) -> None:
        scored = score_candidate("Abhilash", ABHILASH)
        assert scored.signals["exact"] == 1.0
        assert scored.confidence > AUTO_SEND_CONFIDENCE

    def test_a_nickname_matches_through_the_variants(self) -> None:
        scored = score_candidate("Abhi", ABHILASH)
        assert scored.signals["exact"] == 1.0, "Abhi is a stored variant"

    def test_the_best_surface_wins_rather_than_the_average(self) -> None:
        """Someone called 'Priya Sharma' who also answers to 'Priya' must
        match 'Priya' at full strength."""
        assert score_candidate("Priya", PRIYA).signals["exact"] == 1.0

    def test_an_unrelated_name_scores_low(self) -> None:
        assert score_candidate("Bartholomew", ABHILASH).confidence < 0.4

    def test_the_prior_cannot_rescue_a_bad_match(self) -> None:
        """Talking to someone often must never turn a wrong name right."""
        chatty = person("u-x", "Zainab", prior=1.0)
        assert score_candidate("Abhilash", chatty).confidence < 0.4

    def test_the_prior_separates_otherwise_equal_matches(self) -> None:
        """Below the ceiling, who you actually talk to breaks the tie."""
        often = person("u-a", "Priyanka", prior=1.0)
        rarely = person("u-b", "Priyanka", prior=0.0)
        assert (
            score_candidate("Priyank", often).confidence
            > score_candidate("Priyank", rarely).confidence
        )

    def test_the_prior_does_not_silently_choose_between_namesakes(self) -> None:
        """Two people named exactly "Priya" are indistinguishable by name.

        Messaging one of them daily is a decent guess at who was meant — but
        acting on a guess is how a private message reaches the wrong person.
        The prior may order the choices; it may not make the choice.
        """
        book = [person("u-a", "Priya", prior=1.0), person("u-b", "Priya", prior=0.0)]
        result = resolve("Priya", book)

        assert result.requires_confirmation
        # It still ranks the likely one first, so the question is one tap.
        assert result.best is not None
        assert result.best.candidate.target_id == "u-a"


class TestDecisions:
    def test_a_clear_name_is_confident(self) -> None:
        result = resolve("Abhilash", BOOK)
        assert result.decision == "confident"
        assert result.best is not None
        assert result.best.candidate.target_id == "u-abhilash"

    def test_two_people_with_one_name_is_ambiguous(self) -> None:
        """The most dangerous case in the product: maximum confidence in two
        different people at the same time."""
        book = [person("u-1", "Priya Sharma", "Priya"), person("u-2", "Priya Nair", "Priya")]
        result = resolve("Priya", book)

        assert result.decision == "ambiguous"
        assert result.best is not None
        assert result.best.confidence > 0.8, "both matched well — that is the point"
        assert "too close to call" in result.reason

    def test_an_unknown_name_is_unresolved(self) -> None:
        result = resolve("Bartholomew", BOOK)
        assert result.decision == "unresolved"

    def test_an_empty_address_book_is_unresolved(self) -> None:
        assert resolve("Abhilash", []).decision == "unresolved"

    def test_groups_are_never_sent_to_unprompted(self) -> None:
        """One wrong word reaches everyone, so the blast radius always earns a
        confirmation however certain the name match is."""
        result = resolve("Developers", BOOK)
        assert result.decision == "ambiguous"
        assert result.best is not None
        assert result.best.candidate.target_id == "g-devs"
        assert "groups are always confirmed" in result.reason

    def test_a_name_that_sounds_alike_but_looks_different_asks(self) -> None:
        """ "Mira" for "Meera" is a perfect phonetic match with almost no
        spelling overlap. Probably right — but "probably" earns a question,
        not a delivery."""
        result = resolve("Mira", [MEERA, RAVI])
        assert result.requires_confirmation
        assert result.best is not None
        assert result.best.candidate.target_id == "u-meera"

    def test_a_full_name_settles_what_a_first_name_cannot(self) -> None:
        """The reason a last name is collected at all.

        Two Haris. "Hari" is a coin toss and has to stay one. "Hari Prasad"
        is an exact hit on one of them and nothing but a sound-alike on the
        other, and refusing it would be the product declining to hear the
        disambiguation somebody had just volunteered.

        It needed a rule of its own, because the separation check overruled
        it: the loser still scores 0.90 for "Hari" being wholly contained in
        "Hari Prasad" by sound, which puts the gap at 0.10 — under the 0.12
        bar. So the clearest signal the resolver has was being beaten by the
        vaguest.
        """
        book = [
            person("u-1", "Hari", "Hari Prasad"),
            person("u-2", "Hari", "Hari Kumar"),
        ]

        decisive = resolve("Hari Prasad", book)

        assert decisive.decision == "confident"
        assert decisive.best is not None
        assert decisive.best.candidate.target_id == "u-1"
        # Either rule may claim it — the verbatim check runs first and the
        # normalised one catches what it does not — and the assertion that
        # matters is which person, not which branch. Pinning the branch here
        # made this fail the moment the verbatim rule was added, for a
        # behaviour that had not changed at all.
        assert decisive.reason

    def test_the_bare_first_name_is_still_a_question(self) -> None:
        # The promise the rule above must not break. Said separately from the
        # test it belongs to, because this is the assertion that matters if
        # the exact-match shortcut is ever loosened.
        book = [
            person("u-1", "Hari", "Hari Prasad"),
            person("u-2", "Hari", "Hari Kumar"),
        ]

        assert resolve("Hari", book).decision == "ambiguous"

    def test_two_exact_matches_are_still_a_question(self) -> None:
        """Exactly one exact match, or none of this applies.

        Two people who both answer to the words that were said is the
        genuinely ambiguous case, and an exact-match shortcut that fired on
        the first of them would be a coin toss with a better reason string.
        """
        book = [person("u-1", "Hari", "Hari P"), person("u-2", "Hari", "Hari K")]

        assert resolve("Hari", book).decision == "ambiguous"

    def test_a_near_miss_on_a_full_name_is_not_exact(self) -> None:
        # One letter out. A typo or a mishearing, and the shortcut must not
        # treat it as the volunteered disambiguation it nearly is.
        book = [
            person("u-1", "Hari", "Hari Prasad"),
            person("u-2", "Hari", "Hari Kumar"),
        ]

        assert resolve("Hari Prasadd", book).decision == "ambiguous"

    def test_an_exactly_named_group_is_still_confirmed(self) -> None:
        # The group rule keeps its last word. One wrong name reaching
        # everybody is a worse outcome than one extra tap, and an exact match
        # does not change the blast radius.
        assert resolve("Developers", BOOK).decision == "ambiguous"

    def test_the_question_names_people_by_their_full_names(self) -> None:
        """Otherwise the sentence explains nothing.

        `display_name` is the first name now, so "Priya and Priya are too
        close to call" is what this used to produce — a question that
        restates the problem and reads as a rendering bug.
        """
        book = [
            Candidate(
                target_id="u-1",
                target_type="user",
                display_name="Priya",
                full_name="Priya Sharma",
            ),
            Candidate(
                target_id="u-2",
                target_type="user",
                display_name="Priya",
                full_name="Priya Nair",
            ),
        ]

        reason = resolve("Priya", book).reason

        assert "Priya Sharma" in reason
        assert "Priya Nair" in reason

    def test_the_full_name_is_matched_against_without_being_a_variant(self) -> None:
        # Belt and braces. `name_variants` carries the full name in practice
        # — registration seeds it and the migration backfills it — but the
        # column is editable, and a variant list somebody pruned must not be
        # able to make their own full name unmatchable.
        book = [
            Candidate(
                target_id="u-1",
                target_type="user",
                display_name="Hari",
                full_name="Hari Prasad",
                name_variants=(),
            ),
            Candidate(
                target_id="u-2",
                target_type="user",
                display_name="Hari",
                full_name="Hari Kumar",
                name_variants=(),
            ),
        ]

        found = resolve("Hari Prasad", book)

        assert found.decision == "confident"
        assert found.best is not None
        assert found.best.candidate.target_id == "u-1"

    def test_every_decision_carries_a_reason(self) -> None:
        """A misroute has to be explainable afterwards."""
        for spoken in ("Abhilash", "Priya", "Bartholomew", "Developers"):
            assert resolve(spoken, BOOK).reason


class TestMultipleRecipients:
    def test_two_names_resolve_to_two_people(self) -> None:
        """The example from the brief: 'send this to Abhilash and Uday'."""
        results = resolve_all(["Abhilash", "Uday"], BOOK)
        assert [r.decision for r in results] == ["confident", "confident"]
        assert [r.best.candidate.target_id for r in results if r.best] == [
            "u-abhilash",
            "u-uday",
        ]

    def test_the_same_person_is_never_picked_twice(self) -> None:
        """'Abhilash and Abhi' is one person, said two ways. Delivering twice
        would be a duplicate message, not two recipients."""
        results = resolve_all(["Abhilash", "Abhi"], BOOK)
        chosen = [
            r.best.candidate.target_id
            for r in results
            if r.decision == "confident" and r.best is not None
        ]
        assert len(set(chosen)) == len(chosen)
        assert chosen[0] == "u-abhilash"


# ---------------------------------------------------------------------------
# The evaluation set
# ---------------------------------------------------------------------------
# (spoken, expected target id or None, note). None means the correct outcome is
# to ask rather than to pick — those cases count as correct only if the
# resolver declines.
EVALUATION: list[tuple[str, str | None, str]] = [
    # Plain, as typed.
    ("Abhilash", "u-abhilash", "exact"),
    ("Uday", "u-uday", "exact"),
    ("Meera", "u-meera", "exact"),
    # Case and spacing, as speech-to-text tends to produce.
    ("abhilash", "u-abhilash", "lowercase"),
    ("  Uday  ", "u-uday", "padded"),
    # Honorifics, which Indian speech attaches constantly.
    ("Abhilash garu", "u-abhilash", "Telugu respectful"),
    ("Uday ji", "u-uday", "Hindi respectful"),
    ("Ravi anna", "u-ravi", "Telugu elder-brother"),
    # Nicknames stored as variants.
    ("Abhi", "u-abhilash", "nickname"),
    # Cross-script: said in Telugu, stored in Latin.
    ("అభిలాష్", "u-abhilash", "Telugu script, Latin record"),
    ("ఉదయ్", "u-uday", "Telugu script, Latin record"),
    # Partial names, which is how people actually refer to each other.
    ("Priya", "u-priya", "first name only"),
    ("Ravi", "u-ravi", "first name only"),
    # Mis-hearings a recogniser would plausibly produce.
    ("Abhilesh", "u-abhilash", "one vowel wrong"),
    ("Uddai", "u-uday", "phonetic spelling"),
    # Written after the resolver, to find what it actually gets wrong rather
    # than to confirm what it was built to get right.
    ("Abhilash Reddy", "u-abhilash", "surname we do not have on file"),
    ("Sharma", "u-priya", "surname only"),
    ("Kumar", "u-ravi", "surname only"),
    ("Ravi Kumar", "u-ravi", "full name as stored"),
    ("अभिलाष", "u-abhilash", "Devanagari for a Latin record"),
    ("Udai", "u-uday", "a different romanisation"),
    ("Priya Sharma", "u-priya", "full name"),
    # Cases where declining is the right answer.
    ("Bartholomew", None, "nobody by that name"),
    ("", None, "nothing said"),
    ("the", None, "a stray word, not a name"),
    ("Ram", None, "close to nobody in particular"),
    ("Mira", None, "sounds like Meera but is spelled nothing like it"),
]


class TestAccuracy:
    """The measured figure P5 asks for.

    It covers name resolution only. The other half of real accuracy is how
    well speech-to-text heard the name in the first place, which cannot be
    measured until a real engine and real recordings exist — and which is
    where most of the error will actually live.
    """

    @pytest.mark.parametrize(
        ("spoken", "expected", "note"),
        EVALUATION,
        ids=[f"{note}: {spoken or '(empty)'}" for spoken, _, note in EVALUATION],
    )
    def test_case(self, spoken: str, expected: str | None, note: str) -> None:
        result = resolve(spoken, BOOK)

        if expected is None:
            assert result.requires_confirmation, (
                f"{note!r}: should have declined, chose "
                f"{result.best.candidate.display_name if result.best else 'nothing'}"
            )
            return

        assert result.best is not None, f"{note!r}: found nobody"
        assert result.best.candidate.target_id == expected, (
            f"{note!r}: picked {result.best.candidate.display_name}"
        )

    def test_overall_accuracy_meets_its_floor(self) -> None:
        """Assert a floor rather than an exact number, so a genuine
        improvement does not fail the build — but a regression does."""
        correct = 0
        misroutes: list[str] = []

        for spoken, expected, note in EVALUATION:
            result = resolve(spoken, BOOK)
            if expected is None:
                if result.requires_confirmation:
                    correct += 1
                else:
                    chosen = result.best.candidate.display_name if result.best else "nobody"
                    misroutes.append(f"{note}: sent to {chosen}")
            elif result.best is not None and result.best.candidate.target_id == expected:
                correct += 1
            else:
                chosen = result.best.candidate.display_name if result.best else "nobody"
                misroutes.append(f"{note}: {spoken!r} -> {chosen}")

        accuracy = correct / len(EVALUATION)
        print(f"\nresolver accuracy: {correct}/{len(EVALUATION)} = {accuracy:.1%}")
        for failure in misroutes:
            print(f"  missed: {failure}")

        assert accuracy >= 0.85, f"accuracy fell to {accuracy:.1%}"

    def test_nothing_is_ever_sent_to_the_wrong_person_silently(self) -> None:
        """The rule the feature lives or dies by.

        A wrong pick is recoverable if we asked first. A wrong pick made
        silently is a private message in a stranger's hands. Every case in the
        set must either be right or be a question — never confidently wrong.
        """
        for spoken, expected, note in EVALUATION:
            result = resolve(spoken, BOOK)
            if result.decision != "confident":
                continue
            assert result.best is not None
            assert result.best.candidate.target_id == expected, (
                f"{note!r}: sent to {result.best.candidate.display_name} without asking"
            )


class TestCollectiveNouns:
    """Groups are talked about, not addressed by their exact title.

    Nobody says "send this to developer". They say "the developer group", or
    "the dev team", and the title an administrator typed into a form is
    whichever half of that they happened to prefer. Stripping the collective
    from both sides makes the two halves meet.
    """

    def test_a_group_is_found_by_the_way_people_describe_it(self) -> None:
        result = resolve("developer group", [group("g1", "developer")])

        assert result.best is not None
        assert result.best.candidate.target_id == "g1"
        assert result.best.confidence == 1.0

    def test_the_stripping_works_in_the_other_direction_too(self) -> None:
        """The collective can be in the title rather than in what was said."""
        result = resolve("engineering", [group("g1", "Engineering Team")])

        assert result.best is not None
        assert result.best.confidence == 1.0

    @pytest.mark.parametrize(
        ("spoken", "title"),
        [
            ("dev team", "Dev Group"),
            ("the marketing folks", "Marketing"),
            ("hr channel", "HR"),
        ],
    )
    def test_either_side_may_use_any_collective(self, spoken: str, title: str) -> None:
        result = resolve(spoken, [group("g1", title)])

        assert result.best is not None
        assert result.best.confidence == 1.0

    def test_a_group_actually_called_team_keeps_its_name(self) -> None:
        """Stripping must not erase a name, only a description of one.

        "Team" is a perfectly ordinary thing to call a group, and a rule that
        reduced it to nothing would make it unaddressable.
        """
        assert normalise("Team") == "team"

        result = resolve("team", [group("g1", "Team")])
        assert result.best is not None
        assert result.best.confidence == 1.0

    def test_a_bare_collective_still_names_nobody_in_particular(self) -> None:
        """ "Send it to the group" does not say which group."""
        result = resolve("the group", [group("g1", "Engineering"), group("g2", "Marketing")])

        assert result.decision != "confident"

    def test_a_group_is_never_sent_to_unprompted(self) -> None:
        """Even a perfect title match. The blast radius is the point."""
        result = resolve("developer group", [group("g1", "developer")])

        assert result.decision == "ambiguous"
        assert "confirmed" in result.reason

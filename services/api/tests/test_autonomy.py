"""When the assistant acts, and when it asks.

The decision is four lines of code and most of a product. These pin the two
refusals that confidence is not allowed to override, because both of them are
the kind of rule that gets relaxed by somebody who is looking at a confidence
score and not at what acting on it would cost.
"""

from __future__ import annotations

import pytest

from toktok.core.autonomy import (
    ACT_ON_MONEY,
    ACT_WITHOUT_ASKING,
    acts_on_money,
    acts_without_asking,
    can_undo,
    can_undo_money,
)


class TestActingWithoutAsking:
    def test_a_confident_reading_of_my_own_task_acts(self) -> None:
        # The whole point of the change: a meeting where somebody said in so
        # many words that they would do something should not produce a form.
        assert acts_without_asking(confidence=0.95) is True

    def test_an_unsure_reading_asks(self) -> None:
        assert acts_without_asking(confidence=0.7) is False

    def test_the_bar_is_inclusive(self) -> None:
        # Stated rather than left to a reader of `>=`: a model that returns
        # exactly the threshold is on the acting side of it.
        assert acts_without_asking(confidence=ACT_WITHOUT_ASKING) is True

    def test_nothing_medical_acts_on_its_own(self) -> None:
        """The loudest failure in the system, so it is decided first.

        Medical is the one importance that ignores quiet hours, by design,
        because it is what wakes somebody about medication. A confident
        misreading of a sentence about somebody else's tablets is therefore a
        3 AM alarm, and no confidence score is evidence about that.
        """
        assert acts_without_asking(confidence=0.99, importance="medical") is False

    def test_an_important_task_still_acts(self) -> None:
        # Only medical is held back. "Important" raises the insistence of the
        # nudges; it does not change what a false positive costs.
        assert acts_without_asking(confidence=0.95, importance="important") is True

    def test_nothing_is_created_live_for_somebody_else(self) -> None:
        """A recording is not another person's agreement.

        They were not asked and they did not press record. A live row would
        nag them about a commitment they have never seen, which is the exact
        failure the confirmation gate was built for.
        """
        assert acts_without_asking(confidence=0.99, for_owner=False) is False

    def test_a_task_tied_to_a_place_still_asks(self) -> None:
        """Not a safety rule — an admission about what is missing.

        "Bring a Thums Up when I leave home" needs a saved place and an edge
        to watch, and the extraction produces neither; it has the words
        somebody used and nothing more. Created without asking, it would be a
        task that quietly never fires, which is worse than a card asking one
        question.
        """
        assert acts_without_asking(confidence=0.97, names_a_place=True) is False

    @pytest.mark.parametrize("confidence", [None, "", "high", float("nan")])
    def test_a_confidence_it_cannot_read_asks(self, confidence: object) -> None:
        # Including NaN, which compares false against everything and would
        # otherwise fall through whichever way the comparison happened to be
        # written. Unsure means ask.
        assert acts_without_asking(confidence=confidence) is False  # type: ignore[arg-type]

    def test_a_missing_confidence_asks(self) -> None:
        # An older extraction, or a model that omitted the field. The caller
        # passes 0.0 rather than inventing a number, and 0.0 asks.
        assert acts_without_asking(confidence=0.0) is False


class TestWhetherUndoIsStillTheWord:
    def test_a_fresh_automatic_task_can_be_undone(self) -> None:
        assert can_undo(auto_created=True, state="accepted", reminder_count=0) is True
        assert can_undo(auto_created=True, state="promised", reminder_count=0) is True

    def test_a_task_somebody_made_themselves_cannot(self) -> None:
        # There is nothing to undo. They made it, and "cancel" is the word.
        assert can_undo(auto_created=False, state="accepted", reminder_count=0) is False

    def test_a_task_that_has_already_interrupted_somebody_cannot(self) -> None:
        """What stops "undo" from outliving its meaning.

        A task that has reminded somebody is a task they have seen. Offering
        to undo it a week later reads as a bug, and the ordinary verbs —
        complete, cancel, delete — are the honest ones by then.
        """
        assert can_undo(auto_created=True, state="accepted", reminder_count=1) is False

    @pytest.mark.parametrize("state", ["completed", "cancelled", "snoozed", "nagging", "dismissed"])
    def test_a_task_somebody_has_acted_on_cannot(self, state: str) -> None:
        # Reversing their own decision under the word "undo" would be wrong
        # about whose action is being undone.
        assert can_undo(auto_created=True, state=state, reminder_count=0) is False

    def test_a_suggestion_is_not_undone_either(self) -> None:
        # Nothing happened to undo. A suggestion is dismissed, which is a
        # different word for a different thing, and it already has a button.
        assert can_undo(auto_created=False, state="suggested", reminder_count=0) is False


class TestMoneyIsHeldToAHigherBar:
    """The asymmetry that sets the number.

    A task nobody wanted is an annoyance somebody dismisses. A debt nobody
    agreed to is an argument with a friend, and the app would be the thing
    that started it.
    """

    def test_it_is_stricter_than_the_bar_for_tasks(self) -> None:
        # Asserted as a relationship rather than two literals, so lowering
        # the money bar to the task bar cannot pass unnoticed.
        assert ACT_ON_MONEY > ACT_WITHOUT_ASKING

    def test_a_reading_good_enough_for_a_task_is_not_good_enough_for_a_debt(self) -> None:
        assert acts_without_asking(confidence=0.91) is True
        assert acts_on_money(0.91) is False

    def test_a_plainly_stated_amount_is_recorded(self) -> None:
        assert acts_on_money(0.97) is True

    @pytest.mark.parametrize("confidence", [None, "", "high", float("nan"), 0.0])
    def test_anything_unreadable_asks(self, confidence: object) -> None:
        assert acts_on_money(confidence) is False  # type: ignore[arg-type]


class TestUndoingADebt:
    def test_a_fresh_automatic_entry_can_be_undone(self) -> None:
        assert can_undo_money(auto_created=True, state="open", payments=0) is True

    def test_an_entry_somebody_wrote_themselves_cannot(self) -> None:
        assert can_undo_money(auto_created=False, state="open", payments=0) is False

    def test_an_entry_money_has_moved_against_cannot(self) -> None:
        """The condition that differs from the task rule, and why.

        A task has acted once it has interrupted somebody. A debt has acted
        once money has moved against it — and removing the entry under the
        word "undo" would throw the person's recorded payment away with it.
        """
        assert can_undo_money(auto_created=True, state="open", payments=1) is False

    @pytest.mark.parametrize("state", ["settled", "void"])
    def test_a_decision_already_made_is_not_undone(self, state: str) -> None:
        assert can_undo_money(auto_created=True, state=state, payments=0) is False

"""What happens after the assistant acts, now that it always acts.

This file used to pin the two refusals confidence was not allowed to
override. Both are gone with the gate: every commitment heard becomes a task
immediately, including the medical ones and the ones somebody else owes.

So what is pinned here now is the other half of that bargain — undo, and the
quiet window that medical no longer ignores — plus the absence of the gate
itself, because a decision that is deleted rather than defaulted is the only
kind that cannot be quietly reinstated with a threshold.
"""

from __future__ import annotations

import pytest

from toktok.core import autonomy
from toktok.core import obligations as machine
from toktok.core.autonomy import can_undo, can_undo_money
from toktok.modules.obligations.schemas import MONEY_HEARD, heard_as_money


class TestThereIsNoLongerAGate:
    """The module stopped deciding whether to act.

    `acts_without_asking` took a confidence and two refusals and answered
    "create it" or "propose it". Everything is created now, so there is
    nothing left to ask it — and these assert that the decision is really
    gone rather than defaulted to true somewhere, because a gate that still
    exists is a gate somebody will put a threshold back into.
    """

    def test_the_gate_is_not_there_to_be_called(self) -> None:
        assert not hasattr(autonomy, "acts_without_asking")
        assert not hasattr(autonomy, "ACT_WITHOUT_ASKING")

    def test_nor_the_money_one(self) -> None:
        # What replaced it is a *recognition* bar and lives with the other
        # recognition thresholds — see `schemas.heard_as_money`. Keeping it
        # here would have made it look like the old gate under a new name.
        assert not hasattr(autonomy, "acts_on_money")
        assert not hasattr(autonomy, "ACT_ON_MONEY")

    def test_nothing_is_exempt_from_being_created(self) -> None:
        # The two refusals that used to override confidence. Asserted as
        # absences because each was a named thing somebody could reinstate
        # by accident while fixing something else.
        assert not hasattr(autonomy, "ALWAYS_ASK_IMPORTANCE")


class TestMedicalWaitsForMorningInstead:
    """What was traded for creating medical items without asking.

    Medical was the one importance that ignored quiet hours, which is
    precisely why it was also the one that was never created automatically:
    a false positive was a 3 AM alarm about somebody else's tablets. Now
    that it is created like everything else, the exemption cannot stand.
    """

    @pytest.mark.parametrize("importance", ["normal", "important", "medical"])
    def test_nothing_ignores_the_quiet_window(self, importance: str) -> None:
        assert machine.ignores_quiet_hours(importance) is False  # type: ignore[arg-type]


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


class TestMoneyIsStillRecognisedBeforeItIsRecorded:
    """A floor on *hearing*, which is not the gate that went.

    The gate asked "are we sure enough to act without asking"; there is no
    asking to contrast with any more. This asks "was that sentence about
    money at all", which is the same question `passes` asks about tasks —
    and the schema explicitly tells the model to score low for a price being
    discussed, a joke, or a number that might not be money.
    """

    def test_a_plainly_stated_amount_is_recorded(self) -> None:
        assert heard_as_money(0.95) is True

    def test_a_number_that_might_not_be_money_is_not(self) -> None:
        assert heard_as_money(0.4) is False

    def test_the_bar_is_inclusive(self) -> None:
        assert heard_as_money(MONEY_HEARD) is True

    def test_it_is_lower_than_the_gate_it_replaced(self) -> None:
        # 0.95 was the bar for acting without asking. Keeping it would have
        # kept the gate under another name — most plainly stated debts sit
        # below it, and they are exactly what should now be recorded.
        assert MONEY_HEARD < 0.95

    @pytest.mark.parametrize("confidence", [None, "", "high", float("nan")])
    def test_anything_unreadable_is_not_money(self, confidence: object) -> None:
        assert heard_as_money(confidence) is False  # type: ignore[arg-type]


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

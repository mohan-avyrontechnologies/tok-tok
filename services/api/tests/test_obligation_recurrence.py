"""A task that comes back.

Item 7, stage 2. `reminders` and `obligations` are two tables for one idea
and the reminders are moving across; a reminder can repeat and an obligation
had nowhere to put that.

The hard part is not the columns. `completed` is in `machine.TERMINAL`, so
the obvious reading of "tick off Monday's standup" ends the series — and
`DONE` is how "how many did I finish" is counted, so a repeat landing there
every week would be counted fifty-two times as well as killed. Hence a
separate event: one occurrence is done, the thing itself is not.

`test_reminders_contract.py` pins the same behaviour on the reminder side,
where it has always worked. These two files are the before and after of one
promise.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.exc import IntegrityError

from tests.conftest import register
from toktok.core import obligations as machine
from toktok.core import reminders as rules
from toktok.core.ids import new_id
from toktok.db.models import Obligation
from toktok.db.session import session_scope
from toktok.modules.obligations.service import ObligationService

pytestmark = pytest.mark.integration

DAILY = rules.Recurrence(freq="daily", interval=1, hour=9, minute=0)
WEEKLY = rules.Recurrence(
    freq="weekly", interval=1, by_weekday=(0,), by_monthday=None, hour=9, minute=0
)


async def a_task(
    session: dict[str, Any],
    *,
    recurrence: rules.Recurrence | None = DAILY,
    due_in: dt.timedelta | None = dt.timedelta(hours=2),
    task: str = "the standup",
) -> str:
    """One live task of this person's own, repeating unless told otherwise."""
    now = dt.datetime.now(dt.UTC)
    async with session_scope() as db:
        created = await ObligationService(db).create(
            kind="promise",
            owner_id=session["user"]["id"],
            assigner_id=None,
            task=task,
            source_kind="recording",
            source_id=new_id(),
            deadline_at=now + due_in if due_in else None,
            recurrence=recurrence,
        )
        assert created is not None
        return created.id


async def tick_off(session: dict[str, Any], obligation_id: str) -> Obligation:
    async with session_scope() as db:
        await ObligationService(db).complete(
            user_id=session["user"]["id"], obligation_id=obligation_id
        )
    async with session_scope() as db:
        row = await db.get(Obligation, obligation_id)
        assert row is not None
        await db.refresh(row)
        return row


async def row(obligation_id: str) -> Obligation:
    async with session_scope() as db:
        found = await db.get(Obligation, obligation_id)
        assert found is not None
        return found


class TestTickingOffOneOccurrence:
    async def test_it_stays_live_and_moves_to_the_next_one(self, client: AsyncClient) -> None:
        """The whole point of the stage.

        Still agreed to, still scheduled, deadline advanced. `accepted` and
        not `promised`: nobody has put a time on the next one beyond the rule
        that produced it.
        """
        me = await register(client, email="rec1@example.com")
        task = await a_task(me)
        was = (await row(task)).deadline_at
        assert was is not None

        after = await tick_off(me, task)

        assert after.state == "accepted"
        assert after.deadline_at is not None
        assert after.deadline_at > was
        assert after.freq == "daily"

    async def test_it_is_not_recorded_as_finished(self, client: AsyncClient) -> None:
        """Because it is not.

        `completed_at` and `closed_at` both answer questions about a thing
        that ended. A repeat that filled them in every week would make "what
        did I finish" and "what is still open" disagree with each other.
        """
        me = await register(client, email="rec2@example.com")
        task = await a_task(me)

        after = await tick_off(me, task)

        assert after.completed_at is None
        assert after.closed_at is None
        assert after.state not in machine.TERMINAL

    async def test_the_next_reminder_is_planned_from_the_new_deadline(
        self, client: AsyncClient
    ) -> None:
        # Otherwise the next occurrence arrives with nothing scheduled and
        # the task is live but silent — the failure mode nobody reports.
        me = await register(client, email="rec3@example.com")
        task = await a_task(me)

        after = await tick_off(me, task)

        assert after.next_reminder_at is not None
        assert after.deadline_at is not None
        assert after.next_reminder_at <= after.deadline_at

    async def test_the_chase_counter_starts_again(self, client: AsyncClient) -> None:
        """A new occurrence is a new episode.

        Carried over, a task nagged to its cap last week would reach this
        week's occurrence already silent. The same reason `snooze` and
        `reassign` reset it.
        """
        me = await register(client, email="rec4@example.com")
        task = await a_task(me)
        async with session_scope() as db:
            found = await db.get(Obligation, task)
            assert found is not None
            found.nag_count = 3
            found.snoozed_until = dt.datetime.now(dt.UTC) + dt.timedelta(days=1)

        after = await tick_off(me, task)

        assert after.nag_count == 0
        assert after.snoozed_until is None

    async def test_the_event_log_says_which_act_it_was(self, client: AsyncClient) -> None:
        """ "Why is this still on my list" has to have an answer.

        A row that went from `promised` to `accepted` with no event naming
        the occurrence would read as somebody un-promising it.
        """
        me = await register(client, email="rec5@example.com")
        task = await a_task(me)

        await tick_off(me, task)

        async with session_scope() as db:
            events = await ObligationService(db).events_for(task)
        assert "occurrence_completed" in [event.event for event in events]


class TestWhenItIsTickedOff:
    async def test_ticking_off_early_advances_past_that_occurrence(
        self, client: AsyncClient
    ) -> None:
        """Sunday evening, for Monday's standup.

        Walking from `now` would land on that very Monday and the tick would
        appear to have done nothing. The same rule the reminder sweep
        follows, because it is the same question.
        """
        me = await register(client, email="rec6@example.com")
        task = await a_task(me, recurrence=WEEKLY, due_in=dt.timedelta(days=3))
        before = (await row(task)).deadline_at
        assert before is not None

        after = await tick_off(me, task)

        assert after.deadline_at is not None
        assert after.deadline_at > before

    async def test_ticking_off_an_overdue_one_skips_what_was_missed(
        self, client: AsyncClient
    ) -> None:
        """Three weeks of missed standups do not queue up.

        Advancing from the stored deadline alone would schedule the next
        occurrence in the past, and the sweep would fire it immediately —
        three times, one for each week nobody did anything.
        """
        me = await register(client, email="rec7@example.com")
        task = await a_task(me, due_in=-dt.timedelta(days=21))

        after = await tick_off(me, task)

        assert after.deadline_at is not None
        assert after.deadline_at > dt.datetime.now(dt.UTC)


class TestWhatIsLeftAlone:
    async def test_a_once_only_task_still_completes_for_good(self, client: AsyncClient) -> None:
        """Almost everything in this table, and it must not have changed."""
        me = await register(client, email="rec8@example.com")
        task = await a_task(me, recurrence=None)

        after = await tick_off(me, task)

        assert after.state == "completed"
        assert after.completed_at is not None
        assert after.closed_at is not None

    async def test_a_repeat_already_finished_is_not_revived(self, client: AsyncClient) -> None:
        """A cancelled repeat stays cancelled.

        `complete` on a terminal row is refused by `apply`, and the
        recurrence branch must not sneak past that check — it would turn
        "I called this off" into a live task every time somebody tapped Done
        on an old row.
        """
        me = await register(client, email="rec9@example.com")
        task = await a_task(me)
        async with session_scope() as db:
            await ObligationService(db).cancel(user_id=me["user"]["id"], obligation_id=task)

        with pytest.raises(machine.IllegalTransitionError):
            await tick_off(me, task)

        assert (await row(task)).state == "cancelled"

    def test_completed_is_still_an_ending(self) -> None:
        """The guard on the shortcut this stage exists to avoid.

        Taking `completed` out of TERMINAL would make a repeat work in about
        four lines, and would also mean a finished task could acquire new
        reminders and that `DONE` counted things nobody finished. If this
        ever fails, the fix went in the wrong place.
        """
        assert "completed" in machine.TERMINAL
        assert sorted(machine.DONE) == ["completed"]

    def test_an_occurrence_is_not_an_answer(self) -> None:
        # A repeat assigned to somebody who has not replied yet has nothing
        # to tick off, so the move does not exist from there.
        assert not machine.can("waiting_for_response", "occurrence_completed")
        assert machine.can("promised", "occurrence_completed")
        assert machine.can("nagging", "occurrence_completed")

    def test_it_comes_back_live_from_everywhere_it_can_be_ticked_off(self) -> None:
        for state in machine.LIVE - {"waiting_for_response"}:
            assert machine.next_state(state, "occurrence_completed") == "accepted"


class TestTheTableRefusesNonsense:
    async def test_a_frequency_the_walker_cannot_read(self, client: AsyncClient) -> None:
        """Checked in the database, not only in Python.

        A `freq` the occurrence walker does not understand is a task that
        stops firing with nothing on screen to show it — so the column is
        not allowed to hold one, whatever writes to it.
        """
        me = await register(client, email="rec10@example.com")
        task = await a_task(me)

        with pytest.raises(IntegrityError):
            async with session_scope() as db:
                found = await db.get(Obligation, task)
                assert found is not None
                found.freq = "fortnightly"

    async def test_an_hour_outside_the_day(self, client: AsyncClient) -> None:
        me = await register(client, email="rec11@example.com")
        task = await a_task(me)

        with pytest.raises(IntegrityError):
            async with session_scope() as db:
                found = await db.get(Obligation, task)
                assert found is not None
                found.at_hour = 24

    async def test_an_interval_of_nothing(self, client: AsyncClient) -> None:
        # "Every 0 days" is not a schedule.
        me = await register(client, email="rec12@example.com")
        task = await a_task(me)

        with pytest.raises(IntegrityError):
            async with session_scope() as db:
                found = await db.get(Obligation, task)
                assert found is not None
                found.interval = 0


class TestTheRuleIsReadBack:
    async def test_what_went_in_comes_out(self, client: AsyncClient) -> None:
        me = await register(client, email="rec13@example.com")
        task = await a_task(me, recurrence=WEEKLY)

        async with session_scope() as db:
            found = await db.get(Obligation, task)
            assert found is not None
            rule = ObligationService.rule_of(found)

        assert rule == WEEKLY

    async def test_a_once_only_task_has_no_rule(self, client: AsyncClient) -> None:
        me = await register(client, email="rec14@example.com")
        task = await a_task(me, recurrence=None)

        async with session_scope() as db:
            found = await db.get(Obligation, task)
            assert found is not None
            assert ObligationService.rule_of(found) is None

    async def test_a_frequency_this_code_does_not_know_reads_as_once_only(self) -> None:
        """A rolled-back migration, not a thing a client can do.

        Reading it as "does not repeat" is the safe wrong answer: the task
        still exists, still nags, and simply does not come back. Handing it
        to the occurrence walker would raise inside a sweep.
        """
        assert ObligationService.rule_of(Obligation(freq="fortnightly")) is None

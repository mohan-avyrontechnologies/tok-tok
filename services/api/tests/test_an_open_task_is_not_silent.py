"""A task with no time and no place must still say something.

It said nothing, ever. The reasoning in `schedule_for` was that an agreement
with no "by when" has nothing to remind about, and inventing a deadline would
be inventing a fact about the work — right about the deadline and wrong about
the reminder. "Call the bank" is a thing somebody asked to be reminded of,
and silence decided on their behalf that they did not mean it.

Three things are tested, and the third is the one that would otherwise rot:

**That it speaks**, after the chosen delay, and then keeps asking on the
ordinary nag interval until it is done or snoozed.

**That the delay is a reminder and not a deadline.** Nothing is written to
`deadline_at`, so the task never goes overdue and is never described as due
at a time nobody said. Getting this wrong would be the invented fact the old
behaviour was right to refuse.

**That the things which should stay quiet still do.** A place trigger is
reminded by a doorway; "only when I ask" is a choice; and an unaccepted task
is somebody else's question. All three reach the same branch and must come
out of it silent.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import auth_headers, register
from toktok.core import obligations as machine
from toktok.db.models import Obligation, Place
from toktok.db.session import session_scope
from toktok.modules.obligations.service import ObligationService

pytestmark = pytest.mark.integration

NOW = dt.datetime(2026, 10, 27, 10, 0, tzinfo=dt.UTC)


def quiet_policy(open_tasks: str) -> machine.Policy:
    """A policy with quiet hours off, so only the delay is under test."""
    return machine.policy_for(
        quiet_hours_enabled=False,
        quiet_start_hour=0,
        quiet_end_hour=0,
        open_tasks=open_tasks,
    )


def plan(open_tasks: str = "after_1h", **over: Any) -> machine.Schedule:
    fields: dict[str, Any] = {
        "state": "accepted",
        "created_at": NOW,
        "deadline_at": None,
        "reminder_count": 0,
        "now": NOW,
        "policy": quiet_policy(open_tasks),
    }
    fields.update(over)
    return machine.schedule_for(**fields)


class TestTheDelay:
    def test_an_open_task_is_scheduled_rather_than_silent(self) -> None:
        # The whole bug, in one assertion. This returned None.
        assert plan().next_reminder_at == NOW + dt.timedelta(hours=1)

    @pytest.mark.parametrize(
        "choice, after",
        [
            ("immediately", dt.timedelta(0)),
            ("after_1h", dt.timedelta(hours=1)),
            ("after_4h", dt.timedelta(hours=4)),
        ],
    )
    def test_each_choice_does_what_it_says(self, choice: str, after: dt.timedelta) -> None:
        assert plan(choice).next_reminder_at == NOW + after

    def test_only_when_i_ask_is_silent(self) -> None:
        """The one way back to the old behaviour, and it has to work.

        An assistant with no off switch is one that gets muted wholesale, and
        somebody who works from the list rather than from notifications
        should be able to say so.
        """
        assert plan("when_i_ask").next_reminder_at is None

    def test_the_default_is_not_immediately(self) -> None:
        """The judgement call, pinned so it is a decision and not a drift.

        A meeting produces four action items at once. Immediately means four
        notifications while people are still standing up from the table,
        about work they have just finished discussing — which is the fastest
        way to make somebody turn tasks off altogether.
        """
        assert machine.DEFAULT_OPEN_TASKS == "after_1h"
        assert machine.open_task_delay(None) == dt.timedelta(hours=1)

    def test_an_unreadable_setting_still_speaks(self) -> None:
        """Coerced to the default, not to silence.

        This arrives from a column an older deploy may not have written and
        from a client that may be a version ahead. Reading an unknown value
        as "say nothing" would reintroduce exactly the bug, invisibly and for
        one account at a time.
        """
        assert machine.open_task_delay("eventually") == dt.timedelta(hours=1)
        assert machine.open_task_delay("") == dt.timedelta(hours=1)


class TestItIsAReminderNotADeadline:
    def test_no_deadline_is_invented(self) -> None:
        """The thing the old behaviour was right about.

        A task with no "by when" has no deadline, and writing one would be
        inventing a fact about the work — it would then go *overdue*, be
        described as late, and escalate to whoever was waiting. The delay is
        a reminder time and nothing else.
        """
        scheduled = plan()

        assert scheduled.next_reminder_at is not None
        # Still `accepted`. Nothing about the state changed, and no deadline
        # machinery can apply to it.
        assert scheduled.state == "accepted"
        assert scheduled.escalate is False

    async def test_the_row_keeps_a_null_deadline(self, client: AsyncClient) -> None:
        """Scheduled, and still with no deadline on it.

        The two have to be true at once, which is the whole distinction: a
        reminder time is when to speak, and a deadline is a claim about when
        the work is owed. Writing the second to get the first would make the
        task go overdue, be described as late, and escalate to whoever was
        waiting — about a date nobody ever said.
        """
        session = await register(client, email="open-dl@example.com", display_name="Anil")

        async with session_scope() as db:
            made = await ObligationService(db).create(
                kind="promise",
                owner_id=session["user"]["id"],
                assigner_id=None,
                task="Call the bank",
                source_kind="recording",
                source_id="rec-open-dl",
            )
            assert made is not None

        async with session_scope() as db:
            row = await db.scalar(
                select(Obligation).where(Obligation.owner_id == session["user"]["id"])
            )
        assert row is not None
        assert row.next_reminder_at is not None
        assert row.deadline_at is None
        # And it cannot reach the states that only a deadline produces.
        assert row.state == "accepted"


class TestWhatStaysQuiet:
    def test_a_place_trigger_is_reminded_by_a_doorway(self) -> None:
        """Its reminder is the place, not a clock.

        Starting a timer beside it would fire at a desk an hour after the
        task was created, about somewhere the person had not been — which is
        the reminder arriving at precisely the wrong moment rather than no
        reminder at all.
        """
        assert plan(watched_place=True).next_reminder_at is None

    def test_a_task_waiting_to_be_accepted_says_nothing(self) -> None:
        """`suggested` is outside `LIVE`, which is what produces this.

        Worth asserting anyway, because it is the interaction between two
        features that each have a good reason: an open task must speak, and a
        task somebody has not agreed to must not. The second wins, and if it
        ever stopped winning this is the test that would say so.
        """
        assert plan(state="suggested").next_reminder_at is None

    def test_a_finished_task_says_nothing(self) -> None:
        for done in ("completed", "cancelled", "dismissed", "declined"):
            assert plan(state=done).next_reminder_at is None

    def test_a_deadline_still_wins(self) -> None:
        # The ordinary path, untouched: a task with a deadline is reminded
        # about on the lead times, not an hour after it was made.
        deadline = NOW + dt.timedelta(days=2)

        scheduled = plan(deadline_at=deadline)

        assert scheduled.next_reminder_at == deadline - dt.timedelta(hours=24)


class TestThenItKeepsAsking:
    def test_the_nag_interval_takes_over(self) -> None:
        """Every 15 minutes, 5 for important and medical.

        The intervals already existed — this is what a place or time trigger
        has always done — and the open-task delay deliberately reuses them
        rather than inventing a third cadence. Asserted here because the
        reuse is the design: one chase loop, whatever started it.
        """
        nagging = machine.schedule_for(
            state="nagging",
            created_at=NOW,
            deadline_at=None,
            reminder_count=0,
            now=NOW,
            policy=quiet_policy("after_1h"),
            last_nag_at=NOW,
        )

        assert nagging.next_reminder_at == NOW + dt.timedelta(minutes=15)

    @pytest.mark.parametrize("importance", ["important", "medical"])
    def test_an_insistent_task_asks_every_five(self, importance: machine.Importance) -> None:
        nagging = machine.schedule_for(
            state="nagging",
            created_at=NOW,
            deadline_at=None,
            reminder_count=0,
            now=NOW,
            policy=quiet_policy("after_1h"),
            last_nag_at=NOW,
            importance=importance,
        )

        assert nagging.next_reminder_at == NOW + dt.timedelta(minutes=5)

    def test_the_sweep_starts_the_chase_rather_than_repeating_the_first_touch(self) -> None:
        """Source-level, because what matters is *which event* it fires.

        `triggered` is what moves the row into `nagging`, which is what makes
        the chase repeat and what gives it the chime and the spoken line. Any
        other event — or none — would deliver the first reminder and then go
        quiet again, which is the bug wearing a notification.

        And once: `state != "nagging"` is the guard. A place crossing can
        happen twice in an evening and restart a chase; a clock reaching its
        moment cannot, and re-triggering would reset the nag count on every
        pass. Eight migrated reminders were found being chased for ever that
        way.
        """
        from pathlib import Path

        engine = (
            Path(__file__).resolve().parents[1] / "toktok" / "modules" / "obligations" / "engine.py"
        ).read_text(encoding="utf-8")

        branch = engine[engine.index("# A task with no time and no place, reaching") :]
        branch = branch[: branch.index("counts[") + 40]

        assert 'triggers.trigger_of(obligation.trigger) == "none"' in branch
        assert "deadline is None" in branch
        assert 'state != "nagging"' in branch
        assert "_asleep(obligation, now=now)" in branch
        assert 'event = "triggered"' in branch


class TestTheSetting:
    async def test_it_is_on_the_profile_and_can_be_changed(self, client: AsyncClient) -> None:
        session = await register(client, email="open-set@example.com", display_name="Anil")

        before = await client.get("/v1/users/me", headers=auth_headers(session))
        assert before.status_code == 200, before.text
        assert before.json()["open_task_reminders"] == "after_1h"

        changed = await client.patch(
            "/v1/users/me",
            json={"open_task_reminders": "when_i_ask"},
            headers=auth_headers(session),
        )

        assert changed.status_code == 200, changed.text
        assert changed.json()["open_task_reminders"] == "when_i_ask"

    async def test_a_word_the_server_does_not_know_is_refused(self, client: AsyncClient) -> None:
        """Refused on write, coerced on read, and the asymmetry is deliberate.

        A stale column must not silence somebody, so reading falls back to
        the default. A *request* carrying an unknown word is a client bug,
        and answering "saved" to a setting that was not saved is how somebody
        comes to believe they chose silence and gets reminded anyway.
        """
        session = await register(client, email="open-bad@example.com", display_name="Anil")

        refused = await client.patch(
            "/v1/users/me",
            json={"open_task_reminders": "eventually"},
            headers=auth_headers(session),
        )

        assert refused.status_code == 422, refused.text

    async def test_the_choice_reaches_the_schedule(self, client: AsyncClient) -> None:
        """End to end: the setting, then a task, then its reminder time.

        The part that could silently not work. `schedule_for` is pure and
        `policy_for` is pure, and between them sits a database read that has
        to actually happen for either to matter.
        """
        session = await register(client, email="open-e2e@example.com", display_name="Anil")
        await client.patch(
            "/v1/users/me",
            json={"open_task_reminders": "immediately"},
            headers=auth_headers(session),
        )

        async with session_scope() as db:
            made = await ObligationService(db).create(
                kind="promise",
                owner_id=session["user"]["id"],
                assigner_id=None,
                task="Call the bank",
                source_kind="recording",
                source_id="rec-open-e2e",
            )
            assert made is not None
            immediate = made.next_reminder_at

        await client.patch(
            "/v1/users/me",
            json={"open_task_reminders": "when_i_ask"},
            headers=auth_headers(session),
        )

        async with session_scope() as db:
            silent = await ObligationService(db).create(
                kind="promise",
                owner_id=session["user"]["id"],
                assigner_id=None,
                task="Call the other bank",
                source_kind="recording",
                source_id="rec-open-e2e-2",
            )
            assert silent is not None

        assert immediate is not None
        assert silent.next_reminder_at is None

    async def test_a_task_with_a_place_is_unaffected_by_the_setting(
        self, client: AsyncClient
    ) -> None:
        session = await register(client, email="open-place@example.com", display_name="Anil")

        async with session_scope() as db:
            place = Place(
                id="plc-open-test",
                user_id=session["user"]["id"],
                label="Home",
                kind="home",
                latitude=17.4,
                longitude=78.4,
                radius_m=150,
            )
            db.add(place)
            await db.flush()
            made = await ObligationService(db).create(
                kind="promise",
                owner_id=session["user"]["id"],
                assigner_id=None,
                task="Take the tablets",
                source_kind="recording",
                source_id="rec-open-place",
                trigger="arrive",
                place_id=place.id,
            )
            assert made is not None

        assert made.next_reminder_at is None


class TestTheDeadFieldIsGone:
    def test_asked_by_text_is_not_in_the_api(self) -> None:
        """A field with no column behind it that nothing ever set.

        It was always null, so every client branch reading it was
        unreachable — and it read as the mirror of `for_text`, which it was
        not. Removed rather than wired up: there is no column to wire it to,
        and the case it claimed to cover ("asked by Amma") needs no decision
        from anybody, because the task is yours either way.
        """
        from toktok.modules.obligations.schemas import ViewItem

        assert "asked_by_text" not in ViewItem.model_fields
        assert "for_text" in ViewItem.model_fields

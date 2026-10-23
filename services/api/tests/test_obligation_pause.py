"""Held until the person says otherwise.

Item 7, stage 3, and the second of the two things a reminder could do that an
obligation could not.

A column rather than a state, which is the decision these tests are mostly
about. `state` says where the work has got to, so a `paused` state would have
to replace whichever of those was true and leave nothing to resume *to* —
something `promised` has to come back `promised`, not come back `accepted`
having forgotten that the owner put a time on it themselves.

The third assertion in `TestNothingSpeaksWhileItIsHeld` is the one that would
have been missed. Fences are handed to Android and re-fetched when the app
next asks, so the phone can still be holding a fence registered before the
hold went on, and a crossing arrives for a task that is supposed to be quiet.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, register
from toktok.core import obligations as machine
from toktok.core import reminders as rules
from toktok.core.errors import ValidationError
from toktok.core.ids import new_id
from toktok.db.models import Obligation
from toktok.db.session import session_scope
from toktok.modules.obligations.service import ObligationService

pytestmark = pytest.mark.integration

DAILY = rules.Recurrence(freq="daily", interval=1, hour=9, minute=0)


async def a_repeat(
    session: dict[str, Any],
    *,
    recurrence: rules.Recurrence | None = DAILY,
    place_id: str | None = None,
    trigger: str = "none",
    due_in: dt.timedelta | None = dt.timedelta(hours=2),
) -> str:
    now = dt.datetime.now(dt.UTC)
    async with session_scope() as db:
        created = await ObligationService(db).create(
            kind="promise",
            owner_id=session["user"]["id"],
            assigner_id=None,
            task="the standup",
            source_kind="recording",
            source_id=new_id(),
            deadline_at=now + due_in if due_in else None,
            recurrence=recurrence,
            place_id=place_id,
            trigger=trigger,
        )
        assert created is not None
        return created.id


async def hold(session: dict[str, Any], obligation_id: str, *, paused: bool = True) -> Obligation:
    async with session_scope() as db:
        await ObligationService(db).set_paused(
            user_id=session["user"]["id"], obligation_id=obligation_id, paused=paused
        )
    return await row(obligation_id)


async def row(obligation_id: str) -> Obligation:
    async with session_scope() as db:
        found = await db.get(Obligation, obligation_id)
        assert found is not None
        return found


async def a_place(session: dict[str, Any], client: AsyncClient) -> str:
    response = await client.post(
        "/v1/places",
        json={
            "label": "Office",
            "kind": "office",
            "latitude": 17.4,
            "longitude": 78.4,
            "radius_m": 150,
        },
        headers=auth_headers(session),
    )
    assert response.status_code == 201, response.text
    place_id: str = response.json()["id"]
    return place_id


class TestHoldingAndStartingAgain:
    async def test_the_state_it_was_in_survives(self, client: AsyncClient) -> None:
        """The whole reason this is a column.

        A `paused` state would have had to overwrite `promised`, and then
        resuming would have had to guess what to put back.
        """
        me = await register(client, email="pau1@example.com")
        task = await a_repeat(me)
        assert (await row(task)).state == "promised"

        held = await hold(me, task)

        assert held.paused_at is not None
        assert held.state == "promised"

        again = await hold(me, task, paused=False)

        assert again.paused_at is None
        assert again.state == "promised"

    async def test_holding_unschedules_it(self, client: AsyncClient) -> None:
        me = await register(client, email="pau2@example.com")
        task = await a_repeat(me)
        assert (await row(task)).next_reminder_at is not None

        held = await hold(me, task)

        assert held.next_reminder_at is None

    async def test_starting_again_catches_up_rather_than_replaying(
        self, client: AsyncClient
    ) -> None:
        """Three weeks held is not twenty-one notifications.

        The deadline is walked forward to the next real occurrence, the same
        thing `set_paused` does on the reminder side. Without it, resuming
        hands the sweep a deadline three weeks in the past and it fires
        immediately, once for every occurrence that went by.
        """
        me = await register(client, email="pau3@example.com")
        task = await a_repeat(me, due_in=-dt.timedelta(days=21))
        await hold(me, task)

        again = await hold(me, task, paused=False)

        assert again.deadline_at is not None
        assert again.deadline_at > dt.datetime.now(dt.UTC)
        assert again.next_reminder_at is not None

    async def test_the_chase_starts_fresh(self, client: AsyncClient) -> None:
        me = await register(client, email="pau4@example.com")
        task = await a_repeat(me)
        async with session_scope() as db:
            found = await db.get(Obligation, task)
            assert found is not None
            found.nag_count = 3
            found.snoozed_until = dt.datetime.now(dt.UTC) + dt.timedelta(days=1)
        await hold(me, task)

        again = await hold(me, task, paused=False)

        assert again.nag_count == 0
        assert again.snoozed_until is None

    async def test_both_acts_are_in_the_log(self, client: AsyncClient) -> None:
        """ "Why did this stop reminding me" needs an answer.

        Nothing happened to the commitment, so there is no transition to
        record — which is exactly why the event has to be written explicitly
        rather than falling out of `apply`.
        """
        me = await register(client, email="pau5@example.com")
        task = await a_repeat(me)

        await hold(me, task)
        await hold(me, task, paused=False)

        async with session_scope() as db:
            events = [event.event for event in await ObligationService(db).events_for(task)]
        assert "paused" in events
        assert "resumed" in events


class TestNothingSpeaksWhileItIsHeld:
    async def test_the_time_sweep_passes_it_over(self, client: AsyncClient) -> None:
        me = await register(client, email="pau6@example.com")
        task = await a_repeat(me)
        await hold(me, task)
        # Put a reminder back on the row by hand: `update` re-plans the
        # schedule whenever a deadline is edited, and would do this for real.
        async with session_scope() as db:
            found = await db.get(Obligation, task)
            assert found is not None
            found.next_reminder_at = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1)

        async with session_scope() as db:
            due = await ObligationService(db).due(now=dt.datetime.now(dt.UTC))

        assert task not in {obligation.id for obligation in due}

    async def test_its_place_is_not_worth_watching(self, client: AsyncClient) -> None:
        me = await register(client, email="pau7@example.com")
        place_id = await a_place(me, client)
        task = await a_repeat(me, place_id=place_id, trigger="arrive")
        async with session_scope() as db:
            before = await ObligationService(db).fences(user_id=me["user"]["id"])
        assert place_id in {fence.place_id for fence in before}

        await hold(me, task)

        async with session_scope() as db:
            after = await ObligationService(db).fences(user_id=me["user"]["id"])
        assert place_id not in {fence.place_id for fence in after}

    async def test_walking_past_its_place_fires_nothing(self, client: AsyncClient) -> None:
        """The one that would have been missed.

        Fences live on the phone until the app next asks for them, so a hold
        put on now does not reach a fence registered this morning. The
        crossing arrives and has to be refused here.
        """
        me = await register(client, email="pau8@example.com")
        place_id = await a_place(me, client)
        task = await a_repeat(me, place_id=place_id, trigger="arrive")
        await hold(me, task)

        async with session_scope() as db:
            started = await ObligationService(db).crossed(
                user_id=me["user"]["id"], place_id=place_id, crossing="arrive"
            )

        assert started == []
        assert (await row(task)).state == "promised"

    async def test_and_fires_again_once_it_is_started_again(self, client: AsyncClient) -> None:
        # The other half: the hold is a hold, not a deletion.
        me = await register(client, email="pau9@example.com")
        place_id = await a_place(me, client)
        task = await a_repeat(me, place_id=place_id, trigger="arrive")
        await hold(me, task)
        await hold(me, task, paused=False)

        async with session_scope() as db:
            started = await ObligationService(db).crossed(
                user_id=me["user"]["id"], place_id=place_id, crossing="arrive"
            )

        assert [obligation.id for obligation in started] == [task]


class TestItStillShowsUp:
    async def test_a_held_task_is_still_in_the_views(self, client: AsyncClient) -> None:
        """Held, not hidden.

        Somebody who paused a task has to be able to find it again, and the
        reminder side does the same thing — `list_for` returns `pending` and
        `paused` together.
        """
        me = await register(client, email="pau10@example.com")
        task = await a_repeat(me)
        await hold(me, task)

        views = await client.get("/v1/obligations/views", headers=auth_headers(me))

        everything = [item for bucket in views.json().values() for item in bucket]
        assert task in {item["id"] for item in everything}

    async def test_the_row_says_it_is_held(self, client: AsyncClient) -> None:
        """Otherwise it reads as a task that has silently stopped working.

        That is the failure nobody reports, because there is nothing to see.
        `state` is left alone so filters keep working; the label is what
        changes.
        """
        me = await register(client, email="pau11@example.com")
        task = await a_repeat(me)
        await hold(me, task)

        views = await client.get("/v1/obligations/views", headers=auth_headers(me))

        everything = [item for bucket in views.json().values() for item in bucket]
        shown = next(item for item in everything if item["id"] == task)
        assert shown["paused"] is True
        assert shown["state_label"] == "Paused"
        assert shown["state"] == "promised"


class TestWhatIsRefused:
    async def test_a_once_only_task_cannot_be_held(self, client: AsyncClient) -> None:
        """Holding a one-off for ever is cancelling it with extra steps.

        The reminder rule, kept rather than widened — the column is general,
        so widening is a product decision and not a migration.
        """
        me = await register(client, email="pau12@example.com")
        task = await a_repeat(me, recurrence=None)

        with pytest.raises(ValidationError):
            await hold(me, task)

    async def test_a_finished_task_cannot_be_held(self, client: AsyncClient) -> None:
        me = await register(client, email="pau13@example.com")
        task = await a_repeat(me)
        async with session_scope() as db:
            await ObligationService(db).cancel(user_id=me["user"]["id"], obligation_id=task)

        with pytest.raises(ValidationError):
            await hold(me, task)

    async def test_somebody_elses_task_does_not_exist(self, client: AsyncClient) -> None:
        mine = await register(client, email="pau14a@example.com")
        theirs = await register(client, email="pau14b@example.com")
        task = await a_repeat(mine)

        response = await client.post(f"/v1/obligations/{task}/pause", headers=auth_headers(theirs))

        assert response.status_code == 404
        assert (await row(task)).paused_at is None


class TestOverHttp:
    async def test_pause_and_resume(self, client: AsyncClient) -> None:
        me = await register(client, email="pau15@example.com")
        task = await a_repeat(me)

        held = await client.post(f"/v1/obligations/{task}/pause", headers=auth_headers(me))
        assert held.status_code == 200, held.text
        assert held.json()["paused_at"] is not None

        again = await client.post(f"/v1/obligations/{task}/resume", headers=auth_headers(me))
        assert again.status_code == 200, again.text
        assert again.json()["paused_at"] is None
        assert again.json()["state"] == "promised"


class TestTheBroadcastVocabulary:
    def test_every_machine_event_is_either_broadcastable_or_deliberately_not(self) -> None:
        """The trap this codebase has fallen into three times.

        A closed `Literal` validated inside the broadcast means a missing
        value is a 500 *after* the work has committed, and the test guarding
        it spot-checked six events — so stage 2 added `occurrence_completed`
        to the machine and nothing noticed.

        Asserting the two sets are equal would be wrong: six machine events
        are deliberately not broadcast, because what a client needs to hear
        about the sweep is the state the row landed in, not the internal
        event that moved it. "This became overdue" is the useful sentence;
        `deadline_passed` is bookkeeping.

        So each one is listed instead, with why. A new event is then either
        in `ObligationChange` or added below on purpose — which is the
        decision that was skipped.
        """
        from toktok.realtime.events import ObligationChangedPayload

        allowed = set(ObligationChangedPayload.model_fields["change"].annotation.__args__)  # type: ignore[union-attr]
        reported_as_a_state_instead = {
            # The sweep's own vocabulary. Each is broadcast as the state it
            # produces: `due_soon`, `overdue`, `unacknowledged`, `abandoned`.
            "deadline_approaching",
            "deadline_passed",
            "nudge_cap_reached",
            "overdue_cap_reached",
            # Creation, which goes out as `created` whichever of the two it
            # was — a client refreshing a list does not care whether the row
            # was assigned by somebody or promised to oneself.
            "assigned",
            "self_promised",
        }

        events = set(machine.Event.__args__)  # type: ignore[attr-defined]
        undecided = events - allowed - reported_as_a_state_instead
        assert not undecided, (
            f"{sorted(undecided)}: add to ObligationChange, or to the set above with a reason. "
            "A broadcast with an unlisted change is a 500 after the work has committed."
        )
        assert {"paused", "resumed", "occurrence_completed"} <= allowed

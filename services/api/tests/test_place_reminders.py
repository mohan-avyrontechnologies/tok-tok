"""Confirm a task at a place, and be told about it when you get there.

The chain this covers is the one that failed in the field, and it failed in
four places over two days: the trigger never left the phone, so the row had
`trigger=none`; the fence list was therefore empty, so the phone watched
nothing; no crossing was ever reported, so nothing started chasing; and the
sweep had nothing to find.

Each of those was debugged by querying production, one step at a time. There
was no test that walked the whole chain, which is why a break anywhere in it
looked identical from the phone: silence.

So this walks it end to end through the API, in the order the phone does:

    save a place → confirm a task with a trigger → read the fences →
    report the crossing → sweep → a nudge exists

and then the three ways it must *not* fire, because a reminder that goes off
at the wrong time is worse than one that does not go off at all.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import auth_headers, register
from toktok.config import get_settings
from toktok.db.models import Obligation, ObligationEvent
from toktok.db.session import session_scope
from toktok.modules.obligations.engine import ObligationEngine
from toktok.modules.obligations.service import ObligationService

pytestmark = pytest.mark.integration

#: Somewhere in Hyderabad, and nowhere near anybody's actual home.
HOME = {"latitude": 17.4401, "longitude": 78.3489}


async def person(client: AsyncClient) -> dict[str, Any]:
    return await register(client, email="abhilash@example.com", display_name="Abhilash")


async def a_saved_place(
    client: AsyncClient, me: dict[str, Any], *, label: str = "Home", kind: str = "home"
) -> str:
    response = await client.post(
        "/v1/places",
        headers=auth_headers(me),
        json={"label": label, "kind": kind, "radius_m": 150, **HOME},
    )
    assert response.status_code in (200, 201), response.text
    place_id: str = response.json()["id"]
    return place_id


async def a_suggestion(*, me: dict[str, Any], task: str, source_id: str) -> str:
    """What the extraction leaves behind: a task nobody has agreed to yet."""
    async with session_scope() as db:
        created = await ObligationService(db).create(
            kind="promise",
            owner_id=me["user"]["id"],
            assigner_id=None,
            task=task,
            source_kind="recording",
            source_id=source_id,
            deadline_at=None,
            deadline_text=None,
            evidence=task,
            confidence=0.9,
            suggested=True,
        )
        assert created is not None
        return created.id


async def state_of(obligation_id: str) -> Obligation:
    async with session_scope() as db:
        row = await db.get(Obligation, obligation_id)
        assert row is not None
        return row


class TestTheWholeChain:
    async def test_from_confirming_to_being_nagged(self, client: AsyncClient) -> None:
        """Every step the phone takes, in order, with nothing stubbed.

        Written as one test rather than six on purpose. Six tests that each
        set up their own half of the chain would all have passed while the
        chain itself was broken — which is exactly what happened.
        """
        me = await person(client)
        place_id = await a_saved_place(client, me)
        task_id = await a_suggestion(
            me=me, task="Bring a Thums Up", source_id="01RECTHUMSUP"
        )

        # 1. Confirming, with the trigger in the same request. "Yes, and
        #    remind me when I leave home" is one decision.
        confirmed = await client.post(
            f"/v1/obligations/{task_id}/confirm",
            headers=auth_headers(me),
            json={"trigger": "leave", "place_id": place_id},
        )
        assert confirmed.status_code == 200, confirmed.text
        assert confirmed.json()["trigger"] == "leave"
        assert confirmed.json()["place_id"] == place_id

        # 2. The fence list, which is what the phone hands to Android. This
        #    is the step that reported `watching 0` while the row said
        #    `trigger=none`.
        fences = await client.get("/v1/obligations/fences", headers=auth_headers(me))
        assert fences.status_code == 200, fences.text
        watched = fences.json()["fences"]
        assert [f["place_id"] for f in watched] == [place_id]
        assert watched[0]["leave"] is True
        assert watched[0]["arrive"] is False
        assert watched[0]["radius_m"] == 150

        # 3. The crossing. A conclusion, not a position: no coordinate is in
        #    this request, which is what keeps place reminders out of the
        #    consent that location history needs.
        crossed = await client.post(
            "/v1/obligations/crossings",
            headers=auth_headers(me),
            json={"place_id": place_id, "crossing": "leave"},
        )
        assert crossed.status_code == 200, crossed.text
        assert [item["id"] for item in crossed.json()["started"]] == [task_id]

        row = await state_of(task_id)
        assert row.state == "nagging"
        # Due now, so the next sweep says something rather than waiting out
        # an interval that started before the person left the house.
        assert row.next_reminder_at is not None
        assert row.nag_count == 0

        # 4. The sweep, which is the half that actually speaks.
        # `obligations_notify` on, which is what production runs with. With
        # it off the sweep still decides and still counts, and deliberately
        # returns nothing to deliver — so a test that left it at its default
        # would assert against the switched-off path and prove nothing about
        # the one people are on.
        async with session_scope() as db:
            counts, nudges = await ObligationEngine(db, _llm()).sweep(
                settings=get_settings().model_copy(update={"obligations_notify": True})
            )

        assert counts["nagged"] == 1
        said = [n for n in nudges if n.obligation_id == task_id]
        assert len(said) == 1
        assert said[0].reason == "nagging"
        assert said[0].task == "Bring a Thums Up"
        assert said[0].user_id == me["user"]["id"]

        # And it comes round again, rather than being a single alert.
        after = await state_of(task_id)
        assert after.nag_count == 1
        assert after.next_reminder_at is not None

    async def test_doing_it_stops_the_chase_and_the_watching(
        self, client: AsyncClient
    ) -> None:
        """Done is the way out, and it also takes the fence down.

        A completed task at a place somebody passes every day would otherwise
        keep the geofence registered for ever — battery spent on a boundary
        whose only task is finished.
        """
        me = await person(client)
        place_id = await a_saved_place(client, me)
        task_id = await a_suggestion(me=me, task="Post the letter", source_id="01RECPOST")
        await client.post(
            f"/v1/obligations/{task_id}/confirm",
            headers=auth_headers(me),
            json={"trigger": "leave", "place_id": place_id},
        )
        await client.post(
            "/v1/obligations/crossings",
            headers=auth_headers(me),
            json={"place_id": place_id, "crossing": "leave"},
        )

        await client.post(f"/v1/obligations/{task_id}/complete", headers=auth_headers(me))

        fences = await client.get("/v1/obligations/fences", headers=auth_headers(me))
        assert fences.json()["fences"] == []
        again = await client.post(
            "/v1/obligations/crossings",
            headers=auth_headers(me),
            json={"place_id": place_id, "crossing": "leave"},
        )
        assert again.json()["started"] == []


class TestTheWaysItMustNotFire:
    """A reminder at the wrong moment costs more than one that never came."""

    async def test_a_suggestion_is_not_watched(self, client: AsyncClient) -> None:
        """Nothing is registered for a task nobody has agreed to.

        The gate, at the fence list: the extraction can be wrong, and a
        suggestion that quietly started watching a doorway would be the agent
        acting before anybody said yes.
        """
        me = await person(client)
        place_id = await a_saved_place(client, me)
        task_id = await a_suggestion(me=me, task="Buy milk", source_id="01RECMILK")

        async with session_scope() as db:
            row = await db.get(Obligation, task_id)
            assert row is not None
            # A trigger on an unconfirmed row, which is the worst case: the
            # data is all there and the only thing stopping it is the state.
            row.trigger = "leave"
            row.place_id = place_id

        fences = await client.get("/v1/obligations/fences", headers=auth_headers(me))
        assert fences.json()["fences"] == []

        crossed = await client.post(
            "/v1/obligations/crossings",
            headers=auth_headers(me),
            json={"place_id": place_id, "crossing": "leave"},
        )
        assert crossed.json()["started"] == []
        assert (await state_of(task_id)).state == "suggested"

    async def test_the_wrong_edge_does_nothing(self, client: AsyncClient) -> None:
        """Arriving home does not fire a task set for leaving it."""
        me = await person(client)
        place_id = await a_saved_place(client, me)
        task_id = await a_suggestion(me=me, task="Take the bins out", source_id="01RECBINS")
        await client.post(
            f"/v1/obligations/{task_id}/confirm",
            headers=auth_headers(me),
            json={"trigger": "leave", "place_id": place_id},
        )

        crossed = await client.post(
            "/v1/obligations/crossings",
            headers=auth_headers(me),
            json={"place_id": place_id, "crossing": "arrive"},
        )

        assert crossed.json()["started"] == []
        assert (await state_of(task_id)).state == "accepted"

    async def test_a_snooze_holds_against_a_doorway(self, client: AsyncClient) -> None:
        """A snooze a doorway can override is not a snooze.

        The case that makes this worth a test: somebody snoozes a task while
        standing at home, then leaves. The crossing is real and the trigger
        matches, and it still must not fire.
        """
        me = await person(client)
        place_id = await a_saved_place(client, me)
        task_id = await a_suggestion(me=me, task="Return the book", source_id="01RECBOOK")
        await client.post(
            f"/v1/obligations/{task_id}/confirm",
            headers=auth_headers(me),
            json={"trigger": "leave", "place_id": place_id},
        )
        await client.post(
            f"/v1/obligations/{task_id}/snooze",
            headers=auth_headers(me),
            json={"minutes": 60},
        )

        crossed = await client.post(
            "/v1/obligations/crossings",
            headers=auth_headers(me),
            json={"place_id": place_id, "crossing": "leave"},
        )

        assert crossed.json()["started"] == []

    async def test_somebody_elses_crossing_is_not_mine(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Two people can be at the same place and owe different things."""
        me = await person(client)
        other = await register(second_device, email="uday@example.com", display_name="Uday")
        place_id = await a_saved_place(client, me)
        task_id = await a_suggestion(me=me, task="Water the plants", source_id="01RECPLANT")
        await client.post(
            f"/v1/obligations/{task_id}/confirm",
            headers=auth_headers(me),
            json={"trigger": "leave", "place_id": place_id},
        )

        # The other person reporting a crossing at a place id that is not
        # theirs. Not an error — their phone may legitimately know an id from
        # a share — but it concerns none of their tasks and none of mine.
        crossed = await second_device.post(
            "/v1/obligations/crossings",
            headers=auth_headers(other),
            json={"place_id": place_id, "crossing": "leave"},
        )

        assert crossed.json()["started"] == []
        assert (await state_of(task_id)).state == "accepted"

    async def test_a_deleted_task_is_not_watched(self, client: AsyncClient) -> None:
        """Deleting takes the fence down too, not just the row off the list."""
        me = await person(client)
        place_id = await a_saved_place(client, me)
        task_id = await a_suggestion(me=me, task="Collect the shirts", source_id="01RECSHIRT")
        await client.post(
            f"/v1/obligations/{task_id}/confirm",
            headers=auth_headers(me),
            json={"trigger": "leave", "place_id": place_id},
        )

        await client.post(f"/v1/obligations/{task_id}/delete", headers=auth_headers(me))

        assert (await client.get("/v1/obligations/fences", headers=auth_headers(me))).json()[
            "fences"
        ] == []


class TestChangingYourMindFromTheRow:
    """`PATCH` is the second entry point, and the one the row uses.

    A task confirmed with no trigger — which is every task confirmed before
    the picker existed, and every one confirmed by a tap on a card that lost
    its state — can be given one from its row in Mine. Without this the only
    way back was to cancel it and record the conversation again.
    """

    async def test_a_trigger_can_be_added_afterwards(self, client: AsyncClient) -> None:
        me = await person(client)
        place_id = await a_saved_place(client, me)
        task_id = await a_suggestion(me=me, task="Bring a Thums Up", source_id="01RECTU2")
        await client.post(
            f"/v1/obligations/{task_id}/confirm", headers=auth_headers(me), json={}
        )

        # Confirmed with nothing attached: live, and watching nothing.
        assert (await state_of(task_id)).trigger == "none"
        assert (await client.get("/v1/obligations/fences", headers=auth_headers(me))).json()[
            "fences"
        ] == []

        patched = await client.patch(
            f"/v1/obligations/{task_id}",
            headers=auth_headers(me),
            json={"trigger": "leave", "place_id": place_id},
        )

        assert patched.status_code == 200, patched.text
        assert patched.json()["trigger"] == "leave"
        fences = await client.get("/v1/obligations/fences", headers=auth_headers(me))
        assert [f["place_id"] for f in fences.json()["fences"]] == [place_id]

    async def test_a_trigger_can_be_taken_away_again(self, client: AsyncClient) -> None:
        """And the fence goes with it, which is the part that costs battery."""
        me = await person(client)
        place_id = await a_saved_place(client, me)
        task_id = await a_suggestion(me=me, task="Buy a cable", source_id="01RECCABLE")
        await client.post(
            f"/v1/obligations/{task_id}/confirm",
            headers=auth_headers(me),
            json={"trigger": "leave", "place_id": place_id},
        )

        await client.patch(
            f"/v1/obligations/{task_id}",
            headers=auth_headers(me),
            json={"trigger": "none", "place_id": None},
        )

        assert (await client.get("/v1/obligations/fences", headers=auth_headers(me))).json()[
            "fences"
        ] == []


def _llm() -> Any:
    """The stub, which is what every driver is pinned to in this suite."""
    from toktok.providers.registry import get_llm_provider

    return get_llm_provider()


class TestATriggerThatCouldNeverFireIsRefused:
    """The rule: never answer "saved" for a reminder that cannot happen.

    Three ways to ask for one, and all three used to be accepted in silence —
    which is the worst outcome available, because the person stops watching
    for it.
    """

    async def test_a_time_trigger_without_a_deadline(self, client: AsyncClient) -> None:
        me = await person(client)
        task_id = await a_suggestion(me=me, task="Send the invoice", source_id="01RECINV")

        response = await client.post(
            f"/v1/obligations/{task_id}/confirm",
            headers=auth_headers(me),
            json={"trigger": "time"},
        )

        assert response.status_code == 422, response.text
        assert "time" in response.json()["message"]
        assert (await state_of(task_id)).state == "suggested"

    async def test_a_place_trigger_without_a_place(self, client: AsyncClient) -> None:
        me = await person(client)
        task_id = await a_suggestion(me=me, task="Buy bread", source_id="01RECBREAD")

        response = await client.post(
            f"/v1/obligations/{task_id}/confirm",
            headers=auth_headers(me),
            json={"trigger": "leave"},
        )

        assert response.status_code == 422, response.text
        assert (await state_of(task_id)).state == "suggested"

    async def test_a_trigger_nobody_has_heard_of(self, client: AsyncClient) -> None:
        """Refused rather than quietly turned into no trigger at all.

        `trigger_of` coerces an unknown value to `none` — right for reading a
        column, wrong for a request. A client sending "deadline" instead of
        "time" used to get a `200` with the field silently set to `none`:
        confirmed, apparently scheduled, permanently silent.
        """
        me = await person(client)
        task_id = await a_suggestion(me=me, task="Ring the bank", source_id="01RECBANK")

        response = await client.post(
            f"/v1/obligations/{task_id}/confirm",
            headers=auth_headers(me),
            json={"trigger": "deadline"},
        )

        assert response.status_code == 422, response.text
        assert (await state_of(task_id)).state == "suggested"

    async def test_a_time_trigger_with_a_deadline_is_fine(
        self, client: AsyncClient
    ) -> None:
        """And the legal pair in one request still works."""
        me = await person(client)
        task_id = await a_suggestion(me=me, task="File the return", source_id="01RECFILE")
        soon = (dt.datetime.now(dt.UTC) + dt.timedelta(hours=2)).isoformat()

        response = await client.post(
            f"/v1/obligations/{task_id}/confirm",
            headers=auth_headers(me),
            json={"trigger": "time", "deadline_at": soon},
        )

        assert response.status_code == 200, response.text
        assert response.json()["trigger"] == "time"


class TestTheSameArrivalReportedTwice:
    """Android delivers an arrival the moment a fence is registered.

    Which is reasonable — the answer to "am I inside this?" is yes — and it
    means a phone that re-registers its fences reports arriving at a place it
    never left. Seen on a real device: two arrivals six seconds apart, one
    per foreground sync.

    For a task that fires on *arriving* that is not cosmetic. A crossing
    starts the chase and resets its patience, so the task would start nagging
    again every time the app was opened at that place:
    chase-until-done becoming chase-whenever-you-open-the-app.

    Fixed on both sides. The client no longer re-registers an unchanged set;
    this is the half that does not depend on the client being well behaved,
    because the next handset will have its own quirk.
    """

    async def test_it_does_not_restart_the_chase(self, client: AsyncClient) -> None:
        me = await person(client)
        place_id = await a_saved_place(client, me)
        task_id = await a_suggestion(me=me, task="Water the plants", source_id="01RECARRIVE")
        await client.post(
            f"/v1/obligations/{task_id}/confirm",
            headers=auth_headers(me),
            json={"trigger": "arrive", "place_id": place_id},
        )

        first = await client.post(
            "/v1/obligations/crossings",
            headers=auth_headers(me),
            json={"place_id": place_id, "crossing": "arrive"},
        )
        # The sweep nags once, so the episode is underway.
        async with session_scope() as db:
            await ObligationEngine(db, _llm()).sweep(
                settings=get_settings().model_copy(update={"obligations_notify": True})
            )
        after_one = await state_of(task_id)

        second = await client.post(
            "/v1/obligations/crossings",
            headers=auth_headers(me),
            json={"place_id": place_id, "crossing": "arrive"},
        )

        assert [i["id"] for i in first.json()["started"]] == [task_id]
        # Not an error, and not a second start.
        assert second.status_code == 200, second.text
        assert second.json()["started"] == []

        after_two = await state_of(task_id)
        # The patience that had been spent stays spent. A restart would put
        # `nag_count` back to zero and the escalation clock with it.
        assert after_two.nag_count == after_one.nag_count == 1
        assert after_two.state == "nagging"

    async def test_a_real_second_arrival_still_starts_a_new_episode(
        self, client: AsyncClient
    ) -> None:
        """The window is two minutes, and it is a window rather than a latch.

        Somebody who arrives, is reminded, leaves without doing it and comes
        back an hour later is arriving again — and should be chased again,
        with their full patience. Pinned because the obvious implementation of
        the fix above is "never trigger twice", which would quietly turn every
        repeat visit into silence.
        """
        me = await person(client)
        place_id = await a_saved_place(client, me)
        task_id = await a_suggestion(me=me, task="Collect the parcel", source_id="01RECAGAIN")
        await client.post(
            f"/v1/obligations/{task_id}/confirm",
            headers=auth_headers(me),
            json={"trigger": "arrive", "place_id": place_id},
        )
        await client.post(
            "/v1/obligations/crossings",
            headers=auth_headers(me),
            json={"place_id": place_id, "crossing": "arrive"},
        )

        # An hour on, which is what the event log will say.
        async with session_scope() as db:
            row = await db.get(Obligation, task_id)
            assert row is not None
            row.nag_count = 3
            for event in await db.scalars(
                select(ObligationEvent).where(ObligationEvent.obligation_id == task_id)
            ):
                event.created_at = event.created_at - dt.timedelta(hours=1)

        again = await client.post(
            "/v1/obligations/crossings",
            headers=auth_headers(me),
            json={"place_id": place_id, "crossing": "arrive"},
        )

        assert [i["id"] for i in again.json()["started"]] == [task_id]
        # A new episode: patience restored, which is the whole reason
        # `triggered` is allowed from `nagging` at all.
        assert (await state_of(task_id)).nag_count == 0

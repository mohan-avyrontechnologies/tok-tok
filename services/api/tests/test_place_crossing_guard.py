"""Already being somewhere is not arriving there, and the alert says why.

Two things reported together, both about the same moment: the instant a place
reminder is set while standing in the place it names.

Android answers "am I inside this?" when a fence is registered, by delivering
an enter event for every circle the phone is standing in. Setting a new place
reminder changes the fence set, which re-registers, which produces exactly
that — so a reminder for "near home", set at home, went off in the kitchen.

`place-fences.ts` already suppressed the *re-registration* case within one
process and could never cover this one: the fence set genuinely changed. It
also cannot cover a reboot, where the process starts with no memory. So the
guard lives here, where it outlives both.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, register
from toktok.core.announcements import spoken_alert_line
from toktok.db.models import Obligation
from toktok.db.session import session_scope

pytestmark = pytest.mark.integration


async def a_place(
    client: AsyncClient, session: dict[str, Any], label: str = "Home", kind: str = "home"
) -> str:
    """One saved place.

    `kind` is a parameter because saving a second `home` *replaces* the
    first — a person has one home, and the service deletes the old row to
    say so. A test wanting two places has to ask for two different kinds,
    which this got wrong first time: the second save removed the place the
    first task pointed at, and the foreign key said so.
    """
    response = await client.post(
        "/v1/places",
        json={
            "label": label,
            "kind": kind,
            "latitude": 17.4,
            "longitude": 78.4,
            "radius_m": 150,
        },
        headers=auth_headers(session),
    )
    assert response.status_code == 201, response.text
    place_id: str = response.json()["id"]
    return place_id


async def a_task_at(
    client: AsyncClient, session: dict[str, Any], place_id: str, *, crossing: str = "arrive"
) -> str:
    """A live task set to fire at this place."""
    from toktok.core.ids import new_id
    from toktok.modules.obligations.service import task_key

    async with session_scope() as db:
        obligation = Obligation(
            id=new_id(),
            kind="promise",
            state="accepted",
            task="meet friend",
            task_key=task_key("meet friend"),
            owner_id=session["user"]["id"],
            assigner_id=None,
            waiting_ids=[],
            source_kind="recording",
            source_id=new_id(),
            trigger=crossing,
            place_id=place_id,
            timezone="Asia/Kolkata",
        )
        db.add(obligation)
        await db.flush()
        return obligation.id


async def cross(
    client: AsyncClient,
    session: dict[str, Any],
    place_id: str,
    crossing: str,
    *,
    initial: bool = False,
) -> list[dict[str, Any]]:
    response = await client.post(
        "/v1/obligations/crossings",
        json={"place_id": place_id, "crossing": crossing, "initial": initial},
        headers=auth_headers(session),
    )
    assert response.status_code == 200, response.text
    return response.json()["started"]  # type: ignore[no-any-return]


async def state_of(obligation_id: str) -> tuple[str, bool]:
    async with session_scope() as db:
        row = await db.get(Obligation, obligation_id)
        assert row is not None
        return row.state, row.awaiting_exit


class TestSettingAReminderWhereYouAlreadyAre:
    async def test_it_does_not_fire_on_the_spot(self, client: AsyncClient) -> None:
        """The reported bug.

        The phone reports where it already is; nothing should happen except
        that the task learns to wait.
        """
        session = await register(client, email="pg1@example.com")
        place_id = await a_place(client, session)
        task = await a_task_at(client, session, place_id)

        started = await cross(client, session, place_id, "arrive", initial=True)

        assert started == []
        state, awaiting = await state_of(task)
        assert state == "accepted"
        assert awaiting is True

    async def test_nor_on_a_second_registration_while_still_there(
        self, client: AsyncClient
    ) -> None:
        # A phone sitting at home all afternoon re-registers its fences every
        # time the app is opened. `_just_triggered` cannot catch these — they
        # are hours apart.
        session = await register(client, email="pg2@example.com")
        place_id = await a_place(client, session)
        task = await a_task_at(client, session, place_id)

        for _ in range(3):
            assert await cross(client, session, place_id, "arrive", initial=True) == []

        state, awaiting = await state_of(task)
        assert state == "accepted"
        assert awaiting is True

    async def test_an_arrival_without_a_departure_is_ignored(self, client: AsyncClient) -> None:
        """Even reported as a genuine crossing.

        The window the phone uses to tell an initial state from an arrival is
        fifteen seconds, so a late-delivered initial enter arrives looking
        like the real thing. The server's rule does not depend on that
        window: until a departure is seen, an arrival at this place is not
        one.
        """
        session = await register(client, email="pg3@example.com")
        place_id = await a_place(client, session)
        task = await a_task_at(client, session, place_id)
        await cross(client, session, place_id, "arrive", initial=True)

        started = await cross(client, session, place_id, "arrive")

        assert started == []
        assert (await state_of(task))[0] == "accepted"

    async def test_leaving_and_coming_back_fires(self, client: AsyncClient) -> None:
        """What somebody actually meant by setting it."""
        session = await register(client, email="pg4@example.com")
        place_id = await a_place(client, session)
        task = await a_task_at(client, session, place_id)
        await cross(client, session, place_id, "arrive", initial=True)

        await cross(client, session, place_id, "leave")
        assert (await state_of(task))[1] is False

        started = await cross(client, session, place_id, "arrive")

        assert [row["id"] for row in started] == [task]
        assert (await state_of(task))[0] == "nagging"

    async def test_a_leaving_task_still_fires_on_the_crossing_that_released_it(
        self, client: AsyncClient
    ) -> None:
        """One crossing, two jobs.

        The departure clears the wait *and* triggers anything set to fire on
        leaving. Clearing it after the trigger check would have made a
        "when I leave home" task silently need two departures.
        """
        session = await register(client, email="pg5@example.com")
        place_id = await a_place(client, session)
        task = await a_task_at(client, session, place_id, crossing="leave")
        await cross(client, session, place_id, "arrive", initial=True)

        started = await cross(client, session, place_id, "leave")

        assert [row["id"] for row in started] == [task]


class TestAnOrdinaryArrivalIsUntouched:
    async def test_a_task_set_elsewhere_fires_on_arriving(self, client: AsyncClient) -> None:
        """The behaviour that must not have changed.

        Nothing reported the phone as being inside, so nothing waits. This is
        every task set up before this change existed, which is why the column
        defaults to false.
        """
        session = await register(client, email="pg6@example.com")
        place_id = await a_place(client, session)
        task = await a_task_at(client, session, place_id)

        started = await cross(client, session, place_id, "arrive")

        assert [row["id"] for row in started] == [task]

    async def test_an_initial_report_for_another_place_changes_nothing(
        self, client: AsyncClient
    ) -> None:
        session = await register(client, email="pg7@example.com")
        home = await a_place(client, session, "Home")
        office = await a_place(client, session, "Office", kind="office")
        task = await a_task_at(client, session, home)

        await cross(client, session, office, "arrive", initial=True)
        started = await cross(client, session, home, "arrive")

        assert [row["id"] for row in started] == [task]


class TestTheAlertSaysWhyItFired:
    def test_the_place_leads_the_spoken_line(self) -> None:
        """ "You're near Home: meet friend".

        The place first because it is the reason. A reminder that fired at
        the wrong place otherwise looks exactly like one that fired at the
        right place for a task somebody had forgotten — and a fence is a
        circle around a geocoded point, 800 m across for a locality, which
        has been seen firing twice 52 seconds apart.
        """
        assert spoken_alert_line(what="meet friend", where="Home") == (
            "You're near Home: meet friend"
        )

    @pytest.mark.parametrize(
        ("language", "needle"),
        [("te-IN", "దగ్గర"), ("hi-IN", "पास")],
    )
    def test_it_says_so_in_every_language(self, language: str, needle: str) -> None:
        said = spoken_alert_line(what="meet friend", where="Home", language=language)

        assert needle in said
        assert "Home" in said

    def test_without_a_place_it_is_the_ordinary_sentence(self) -> None:
        # Most tasks have no place, and this must not start claiming one.
        assert spoken_alert_line(what="meet friend") == "You have a task: meet friend"

    def test_waiting_on_somebody_still_wins(self) -> None:
        """A place does not change whose task it is.

        "Hari has not replied" is addressed to the person owed the work, and
        turning that into "You're near Home" would lose the only thing that
        sentence is for.
        """
        assert spoken_alert_line(
            what="send the deck", kind="waiting", who="Hari", where="Home"
        ) == ("Hari has not replied about: send the deck")

    def test_the_words_are_still_never_edited(self) -> None:
        said = "ఒక థమ్స్ అప్ తీసుకోరావాలి"

        assert said in spoken_alert_line(what=said, where="Home", language="te-IN")

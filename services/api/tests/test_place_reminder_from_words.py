"""A reminder that names a place, from the words to the fence.

The reported sentence, end to end:

    "When I'm going back home, remind me to meet my friend Rahul near Aminpur"

said by somebody standing in Hyderabad. What happened before this: the parse
asked what *time* to use, because a place was not a thing a reminder could
have — `REMINDER_SCHEMA` had no field for one and the rule grammar had no
pattern for one — so "near Aminpur" went into the title or into nothing, and
the one place in the sentence that mattered was never looked up at all.

## What is asserted here, and what is asserted elsewhere

Here: the sentence survives the whole journey. Aminpur is read as the place,
home is read as the journey and not confused for it, the title is the task
rather than the sentence, no clock is demanded, and a confirmed place makes a
task a fence can watch.

`test_places_said.py` owns the reading itself, down to each phrasing.
`test_place_search_uses_where_you_are.py` owns the other half of the bug — the
current position reaching the geocoder, which is what makes "Aminpur" the one
near Hyderabad.

## The honest limit

"While going back home" is not a trigger and cannot be. A geofence answers
"is this phone near this circle"; it has nothing about routes, headings or
destinations, so no product built on it can fire "while you are on your way
somewhere". What gets set is a fence at Aminpur, which fires when they are
near Aminpur — on the way home or not. The journey is kept as words on the
task so that what was understood is visible, and the last test here is about
exactly that.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, register
from toktok.db.models import Obligation
from toktok.db.session import session_scope

pytestmark = pytest.mark.integration

#: The sentence from the report, as the recogniser renders it.
REPORTED = "When I'm going back home, remind me to meet my friend Rahul near Aminpur"

#: Roughly the middle of Hyderabad. Where the speaker is, which is context for
#: the lookup and never the answer.
HYDERABAD = (17.385, 78.4867)


async def parse(client: AsyncClient, session: dict[str, Any], text: str) -> dict[str, Any]:
    response = await client.post(
        "/v1/reminders/parse",
        json={"text": text, "timezone": "Asia/Kolkata"},
        headers=auth_headers(session),
    )
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


async def a_place(
    client: AsyncClient, session: dict[str, Any], label: str, kind: str = "custom"
) -> str:
    """One saved place, standing in for a confirmed geocode."""
    response = await client.post(
        "/v1/places",
        json={
            "label": label,
            "kind": kind,
            "latitude": 17.5349,
            "longitude": 78.3416,
            "radius_m": 800,
        },
        headers=auth_headers(session),
    )
    assert response.status_code == 201, response.text
    place_id: str = response.json()["id"]
    return place_id


class TestReadingTheSentence:
    async def test_the_place_is_aminpur_and_not_home(self, client: AsyncClient) -> None:
        """The reported bug, in one assertion.

        Home is where they are going. Aminpur is where the reminder belongs.
        A fence on home would go off in the kitchen about a meeting fifteen
        kilometres away.
        """
        me = await register(client, email="pw1@example.com")

        preview = await parse(client, me, REPORTED)

        assert preview["place_text"] == "Aminpur"
        assert preview["heading_to"] == "home"

    async def test_it_does_not_ask_what_time(self, client: AsyncClient) -> None:
        """A place is an answer to "when".

        This is what the sentence used to get back: "When should I remind you
        about …?" — a question about a clock, for a reminder whose whole
        point was a doorway.
        """
        me = await register(client, email="pw2@example.com")

        preview = await parse(client, me, REPORTED)

        assert preview["needs_clarification"] is False
        assert preview["due_at"] is None

    async def test_the_title_is_the_task_not_the_sentence(self, client: AsyncClient) -> None:
        # Both phrases come out: the place and the journey. What is left is
        # the thing to be reminded about.
        me = await register(client, email="pw3@example.com")

        preview = await parse(client, me, REPORTED)

        title = preview["title"].casefold()
        assert "rahul" in title
        assert "aminpur" not in title
        assert "going back home" not in title

    async def test_a_sentence_with_neither_is_a_task(self, client: AsyncClient) -> None:
        """No time and no place turned out not to be incomplete either.

        This asserted the question, beside the place branch, on the reasoning
        that a request with neither was genuinely missing something. The
        place branch had the better argument all along — a request with no
        clock in it is not an incomplete request — and it now applies here
        too: an open task starts asking after a delay and keeps asking until
        it is done.

        So both cases come back ready to act on, and neither has a time.
        """
        me = await register(client, email="pw4@example.com")

        preview = await parse(client, me, "remind me to call Rahul")

        assert preview["action"] == "create_task"
        assert preview["needs_clarification"] is False
        assert preview["place_text"] == ""
        assert preview["due_at"] is None

    async def test_a_time_and_a_place_keeps_both(self, client: AsyncClient) -> None:
        me = await register(client, email="pw5@example.com")

        preview = await parse(client, me, "remind me tomorrow at 10 AM near Aminpur to meet Rahul")

        assert preview["place_text"] == "Aminpur"
        assert preview["due_at"] is not None


class TestWhenHomeIsNotKnown:
    async def test_it_says_so_rather_than_guessing(self, client: AsyncClient) -> None:
        """ "Home" is not a geocoding question.

        Sent to a geocoder it comes back with a town in Michigan. The right
        answer is on this person's own places list, and when there is nothing
        there the honest move is to say so and let them be asked — which is
        the rule for every ambiguous place in this product.
        """
        me = await register(client, email="pw6@example.com")

        preview = await parse(client, me, REPORTED)

        assert preview["heading_to"] == "home"
        assert preview["destination_known"] is False

    async def test_and_says_nothing_when_it_is_known(self, client: AsyncClient) -> None:
        me = await register(client, email="pw7@example.com")
        await a_place(client, me, "Home", kind="home")

        preview = await parse(client, me, REPORTED)

        assert preview["destination_known"] is True

    async def test_a_locality_is_not_asked_about_this_way(self, client: AsyncClient) -> None:
        # Only the words that mean a saved place are checked against the
        # places list. "Aminpur" is a geocoding question and is answered by
        # the one-time confirmation instead.
        me = await register(client, email="pw8@example.com")

        preview = await parse(client, me, "remind me to meet Rahul near Aminpur")

        assert preview["heading_to"] == ""
        assert preview["destination_known"] is True


class TestCreatingItOnceThePlaceIsChosen:
    async def test_it_becomes_a_task_a_fence_can_watch(self, client: AsyncClient) -> None:
        me = await register(client, email="pw9@example.com")
        place_id = await a_place(client, me, "Aminpur, Sangareddy")

        created = await client.post(
            "/v1/reminders",
            json={
                "title": "Meet my friend Rahul",
                # A place reminder carries an instant it will never reach,
                # which is what this surface has always done for one.
                "due_at": "2099-12-31T00:00:00Z",
                "place_id": place_id,
                "trigger": "arrive",
                "heading_to": "home",
            },
            headers=auth_headers(me),
        )

        assert created.status_code == 201, created.text
        async with session_scope() as db:
            row = await db.get(Obligation, created.json()["id"])
            assert row is not None
            assert row.place_id == place_id
            assert row.trigger == "arrive"

    async def test_the_journey_is_kept_on_the_task(self, client: AsyncClient) -> None:
        """Because no trigger can express it.

        Dropping it would narrow "near Aminpur on the way home" to "near
        Aminpur, ever" — a change to what somebody asked for that they would
        have no way of seeing.
        """
        me = await register(client, email="pw10@example.com")
        place_id = await a_place(client, me, "Aminpur, Sangareddy")

        created = await client.post(
            "/v1/reminders",
            json={
                "title": "Meet my friend Rahul",
                "due_at": "2099-12-31T00:00:00Z",
                "place_id": place_id,
                "trigger": "arrive",
                "heading_to": "home",
            },
            headers=auth_headers(me),
        )

        async with session_scope() as db:
            row = await db.get(Obligation, created.json()["id"])
            assert row is not None
            assert row.place_text == "home"

    async def test_it_is_watched(self, client: AsyncClient) -> None:
        # The fence list is what the phone registers with Android, so this is
        # the difference between a reminder that is set and one that is set
        # and will actually happen.
        me = await register(client, email="pw11@example.com")
        place_id = await a_place(client, me, "Aminpur, Sangareddy")
        await client.post(
            "/v1/reminders",
            json={
                "title": "Meet my friend Rahul",
                "due_at": "2099-12-31T00:00:00Z",
                "place_id": place_id,
                "trigger": "arrive",
            },
            headers=auth_headers(me),
        )

        fences = await client.get("/v1/obligations/fences", headers=auth_headers(me))

        assert fences.status_code == 200, fences.text
        assert place_id in {fence["place_id"] for fence in fences.json()["fences"]}

    async def test_half_a_place_reminder_is_refused(self, client: AsyncClient) -> None:
        """A trigger with no place can never fire.

        Answering "saved" to something that will never happen is the one
        failure a reminder cannot have, so this is a refusal rather than a
        coercion — the same argument `trigger_from_client` makes.
        """
        me = await register(client, email="pw12@example.com")

        refused = await client.post(
            "/v1/reminders",
            json={
                "title": "Meet my friend Rahul",
                "due_at": "2099-12-31T00:00:00Z",
                "trigger": "arrive",
            },
            headers=auth_headers(me),
        )

        assert refused.status_code >= 400

    async def test_somebody_elses_place_cannot_be_used(self, client: AsyncClient) -> None:
        mine = await register(client, email="pw13a@example.com")
        theirs = await register(client, email="pw13b@example.com")
        place_id = await a_place(client, theirs, "Aminpur, Sangareddy")

        refused = await client.post(
            "/v1/reminders",
            json={
                "title": "Meet my friend Rahul",
                "due_at": "2099-12-31T00:00:00Z",
                "place_id": place_id,
                "trigger": "arrive",
            },
            headers=auth_headers(mine),
        )

        assert refused.status_code == 404

    async def test_a_timed_reminder_is_unaffected(self, client: AsyncClient) -> None:
        # Everything that was working has to go on working: the past-time
        # refusal and the horizon are about a clock, and only a place
        # reminder is exempt from them.
        me = await register(client, email="pw14@example.com")
        soon = (dt.datetime.now(dt.UTC) + dt.timedelta(hours=2)).isoformat()

        created = await client.post(
            "/v1/reminders",
            json={"title": "Call the bank", "due_at": soon},
            headers=auth_headers(me),
        )

        assert created.status_code == 201, created.text
        async with session_scope() as db:
            row = await db.get(Obligation, created.json()["id"])
            assert row is not None
            assert row.trigger == "time"
            assert row.place_id is None

    async def test_a_reminder_in_the_past_is_still_refused(self, client: AsyncClient) -> None:
        me = await register(client, email="pw15@example.com")
        gone = (dt.datetime.now(dt.UTC) - dt.timedelta(hours=2)).isoformat()

        refused = await client.post(
            "/v1/reminders",
            json={"title": "Call the bank", "due_at": gone},
            headers=auth_headers(me),
        )

        assert refused.status_code >= 400

"""A reminder set once must not become two.

Found in production rather than in review. "I have a call with Manoj" existed
twice for the same person, created 2.3 seconds apart, with `due_at` values
3.6 seconds apart because each had computed "in twelve minutes" from its own
arrival. One reminder was set; two were stored; nothing on the way in
noticed.

The window is the whole design, and the same query that found the duplicates
is what sets it. It also found "Call Manoj" twice five minutes apart and
"Meeting with Uday" three times across three days — those are decisions, and
a dedupe that swallowed them would be a product refusing to let somebody set
the same reminder twice. A minute is comfortably longer than a retry and
comfortably shorter than changing your mind.
"""

from __future__ import annotations

import datetime as dt

import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, register

pytestmark = pytest.mark.integration


def in_minutes(minutes: int) -> str:
    return (dt.datetime.now(dt.UTC) + dt.timedelta(minutes=minutes)).isoformat()


async def person(client: AsyncClient) -> dict:
    return await register(client, email="abhilash@example.com", display_name="Abhilash")


class TestDoubleSubmit:
    async def test_the_same_reminder_twice_is_one_reminder(self, client: AsyncClient) -> None:
        me = await person(client)
        body = {"title": "I have a call with Manoj", "due_at": in_minutes(12)}

        first = await client.post("/v1/reminders", headers=auth_headers(me), json=body)
        second = await client.post("/v1/reminders", headers=auth_headers(me), json=body)

        assert first.status_code in (200, 201), first.text
        assert second.status_code in (200, 201), second.text
        # The same row, returned twice. Not an error: from the caller's side
        # the request succeeded both times, and "here is the reminder you
        # asked for" is true both times.
        assert second.json()["id"] == first.json()["id"]

        listed = await client.get("/v1/reminders", headers=auth_headers(me))
        titles = [r["title"] for r in listed.json()["reminders"]]
        assert titles.count("I have a call with Manoj") == 1

    async def test_a_different_due_time_does_not_defeat_it(
        self, client: AsyncClient
    ) -> None:
        """The duplicates in production had *different* due times.

        Each computed "in twelve minutes" from its own arrival, so they were
        seconds apart. Matching on `due_at` would have missed exactly the
        case this exists for, which is why the guard matches on the title and
        the window.
        """
        me = await person(client)

        first = await client.post(
            "/v1/reminders",
            headers=auth_headers(me),
            json={"title": "Call the bank", "due_at": in_minutes(12)},
        )
        second = await client.post(
            "/v1/reminders",
            headers=auth_headers(me),
            json={"title": "Call the bank", "due_at": in_minutes(13)},
        )

        assert second.json()["id"] == first.json()["id"]

    async def test_a_different_title_is_a_different_reminder(
        self, client: AsyncClient
    ) -> None:
        me = await person(client)

        first = await client.post(
            "/v1/reminders",
            headers=auth_headers(me),
            json={"title": "Call Manoj", "due_at": in_minutes(10)},
        )
        second = await client.post(
            "/v1/reminders",
            headers=auth_headers(me),
            json={"title": "Call Hari", "due_at": in_minutes(10)},
        )

        assert second.json()["id"] != first.json()["id"]

    async def test_somebody_elses_identical_reminder_is_untouched(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Two people can want the same thing at the same time."""
        me = await person(client)
        other = await register(second_device, email="uday@example.com", display_name="Uday")
        body = {"title": "Standup", "due_at": in_minutes(30)}

        mine = await client.post("/v1/reminders", headers=auth_headers(me), json=body)
        theirs = await second_device.post(
            "/v1/reminders", headers=auth_headers(other), json=body
        )

        assert theirs.json()["id"] != mine.json()["id"]

    async def test_a_cancelled_reminder_does_not_block_a_new_one(
        self, client: AsyncClient
    ) -> None:
        """Setting it again right after cancelling it is a decision.

        The guard looks only at `pending` rows, so cancelling and re-setting
        inside the window works — which is the one thing somebody is most
        likely to do in the first minute.
        """
        me = await person(client)
        body = {"title": "Take the tablet", "due_at": in_minutes(20)}

        first = await client.post("/v1/reminders", headers=auth_headers(me), json=body)
        await client.delete(
            f"/v1/reminders/{first.json()['id']}", headers=auth_headers(me)
        )
        again = await client.post("/v1/reminders", headers=auth_headers(me), json=body)

        assert again.status_code in (200, 201), again.text
        assert again.json()["id"] != first.json()["id"]

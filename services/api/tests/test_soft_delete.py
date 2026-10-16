"""Deleting from the list, without losing the row.

Three promises, and the first two are why this is a soft delete rather than a
`DELETE FROM`.

**It disappears from every view.** Not just the one it was deleted from.

**It never nags again.** Which is the half that matters: a row missing from a
list is cosmetic, while a row the sweep still picks up is a notification about
something somebody deleted.

**The row survives.** The event log points at it, the uniqueness guard needs
it to refuse a duplicate, and a completed task is a fact about what somebody
did — a product that loses that to a tidy-up has a record of your own work
that cannot be trusted.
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


def in_minutes(minutes: int) -> str:
    return (dt.datetime.now(dt.UTC) + dt.timedelta(minutes=minutes)).isoformat()


async def person(client: AsyncClient) -> dict[str, Any]:
    return await register(client, email="abhilash@example.com", display_name="Abhilash")


async def a_task_of_mine(*, me: dict[str, Any], source_id: str) -> str:
    """One obligation, owned by and assigned by the same person.

    Written through the service rather than the API because there is no
    endpoint that creates one — they come out of the extraction pipeline, and
    this test is about deleting, not about how it arrived.
    """
    from toktok.modules.obligations.service import ObligationService

    async with session_scope() as db:
        created = await ObligationService(db).create(
            kind="assignment",
            owner_id=me["user"]["id"],
            assigner_id=me["user"]["id"],
            task="bring tiffin",
            source_kind="message",
            source_id=source_id,
            conversation_id=None,
            deadline_at=None,
            deadline_text=None,
            evidence="bring tiffin when you come",
            confidence=0.9,
        )
        assert created is not None
        return created.id


async def views(client: AsyncClient, me: dict[str, Any]) -> dict[str, Any]:
    response = await client.get("/v1/obligations/views", headers=auth_headers(me))
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def every_title(body: dict[str, Any]) -> list[str]:
    return [item["title"] for view in body.values() for item in view]


class TestDeletingAReminder:
    async def test_it_leaves_every_view(self, client: AsyncClient) -> None:
        me = await person(client)
        created = await client.post(
            "/v1/reminders",
            headers=auth_headers(me),
            json={"title": "Collect the parcel", "due_at": in_minutes(30)},
        )
        reminder_id = created.json()["id"]
        assert "Collect the parcel" in every_title(await views(client, me))

        deleted = await client.post(
            f"/v1/reminders/{reminder_id}/delete", headers=auth_headers(me)
        )

        assert deleted.status_code == 200, deleted.text
        assert "Collect the parcel" not in every_title(await views(client, me))

    async def test_it_leaves_the_reminders_list_too(self, client: AsyncClient) -> None:
        """Every view, not only the merged one."""
        me = await person(client)
        created = await client.post(
            "/v1/reminders",
            headers=auth_headers(me),
            json={"title": "Water the plants", "due_at": in_minutes(30)},
        )
        await client.post(
            f"/v1/reminders/{created.json()['id']}/delete", headers=auth_headers(me)
        )

        listed = await client.get("/v1/reminders", headers=auth_headers(me))
        assert [r["title"] for r in listed.json()["reminders"]] == []

    async def test_deleting_twice_is_not_an_error(self, client: AsyncClient) -> None:
        """A double tap is one answer arriving twice."""
        me = await person(client)
        created = await client.post(
            "/v1/reminders",
            headers=auth_headers(me),
            json={"title": "Pay the bill", "due_at": in_minutes(30)},
        )
        target = f"/v1/reminders/{created.json()['id']}/delete"

        first = await client.post(target, headers=auth_headers(me))
        second = await client.post(target, headers=auth_headers(me))

        assert first.status_code == 200
        assert second.status_code == 200

    async def test_a_deleted_reminder_does_not_block_a_new_one(
        self, client: AsyncClient
    ) -> None:
        """The double-submit guard looks only at live rows.

        Deleting something and immediately setting it again is a decision, and
        the one most likely to follow a delete.
        """
        me = await person(client)
        body = {"title": "Ring the clinic", "due_at": in_minutes(30)}
        created = await client.post("/v1/reminders", headers=auth_headers(me), json=body)
        await client.post(
            f"/v1/reminders/{created.json()['id']}/delete", headers=auth_headers(me)
        )

        again = await client.post("/v1/reminders", headers=auth_headers(me), json=body)

        assert again.json()["id"] != created.json()["id"]
        assert "Ring the clinic" in every_title(await views(client, me))

    async def test_somebody_elses_reminder_is_not_theirs_to_delete(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        me = await person(client)
        other = await register(second_device, email="uday@example.com", display_name="Uday")
        created = await client.post(
            "/v1/reminders",
            headers=auth_headers(me),
            json={"title": "Private thing", "due_at": in_minutes(30)},
        )

        response = await second_device.post(
            f"/v1/reminders/{created.json()['id']}/delete", headers=auth_headers(other)
        )

        assert response.status_code == 404
        assert "Private thing" in every_title(await views(client, me))


class TestDeletingATask:
    """The obligation half, which the first version of this file missed.

    Both endpoints went in together and only reminders were covered, so the
    task one shipped with a `ValidationError` waiting in it: `"deleted"` was
    not in `ObligationChangedPayload.change`, and that validation happens
    inside the broadcast the endpoint calls on its way out — after the delete
    has committed. Same trap as `confirmed`, `dismissed` and `triggered`,
    third time. Hence the typed `ObligationChange` alias, so there is no
    fourth.
    """

    async def test_it_leaves_every_view_and_answers(self, client: AsyncClient) -> None:
        me = await person(client)
        task_id = await a_task_of_mine(me=me, source_id="01MSGSOFTDELETE")

        deleted = await client.post(
            f"/v1/obligations/{task_id}/delete", headers=auth_headers(me)
        )

        assert deleted.status_code == 200, deleted.text
        assert task_id not in [
            item["id"] for view in (await views(client, me)).values() for item in view
        ]

    async def test_deleting_twice_is_not_an_error(self, client: AsyncClient) -> None:
        me = await person(client)
        task_id = await a_task_of_mine(me=me, source_id="01MSGSOFTDELETE2")
        target = f"/v1/obligations/{task_id}/delete"

        first = await client.post(target, headers=auth_headers(me))
        second = await client.post(target, headers=auth_headers(me))

        assert (first.status_code, second.status_code) == (200, 200)

    async def test_it_is_never_nagged_about_again(self, client: AsyncClient) -> None:
        """The half that matters.

        A row missing from a list is cosmetic; a row the sweep still picks up
        is a notification about something somebody deleted.
        """
        me = await person(client)
        task_id = await a_task_of_mine(me=me, source_id="01MSGSOFTDELETE3")
        await client.post(f"/v1/obligations/{task_id}/delete", headers=auth_headers(me))

        async with session_scope() as db:
            row = await db.get(Obligation, task_id)
            assert row is not None, "the row survives; that is the point"
            assert row.deleted_at is not None
            assert row.next_reminder_at is None


class TestCancelledIsNotOutstanding:
    async def test_a_cancelled_reminder_is_done_not_mine(self, client: AsyncClient) -> None:
        """The bug found alongside this work.

        The merge read `status == "completed"` and sent everything else to
        Mine, so a *cancelled* reminder was listed as outstanding work — which
        is how two cancelled copies of one reminder came to be sitting under
        Mine. Obligations have always treated cancelled as finished; the two
        halves of one list now agree.
        """
        me = await person(client)
        created = await client.post(
            "/v1/reminders",
            headers=auth_headers(me),
            json={"title": "Call the bank", "due_at": in_minutes(30)},
        )
        await client.delete(f"/v1/reminders/{created.json()['id']}", headers=auth_headers(me))

        body = await views(client, me)
        assert "Call the bank" not in [item["title"] for item in body["mine"]]
        assert "Call the bank" in [item["title"] for item in body["done"]]


class TestClearingDone:
    async def test_it_clears_finished_rows_and_says_how_many(
        self, client: AsyncClient
    ) -> None:
        me = await person(client)
        for title in ("One", "Two", "Three"):
            created = await client.post(
                "/v1/reminders",
                headers=auth_headers(me),
                json={"title": title, "due_at": in_minutes(30)},
            )
            await client.post(
                f"/v1/reminders/{created.json()['id']}/complete", headers=auth_headers(me)
            )

        cleared = await client.post("/v1/obligations/clear-done", headers=auth_headers(me))

        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["cleared"] == 3
        assert every_title(await views(client, me)) == []

    async def test_it_leaves_unfinished_work_alone(self, client: AsyncClient) -> None:
        """The one thing a clear-all must never do."""
        me = await person(client)
        done = await client.post(
            "/v1/reminders",
            headers=auth_headers(me),
            json={"title": "Finished", "due_at": in_minutes(30)},
        )
        await client.post(
            f"/v1/reminders/{done.json()['id']}/complete", headers=auth_headers(me)
        )
        await client.post(
            "/v1/reminders",
            headers=auth_headers(me),
            json={"title": "Still to do", "due_at": in_minutes(60)},
        )

        await client.post("/v1/obligations/clear-done", headers=auth_headers(me))

        body = await views(client, me)
        assert "Still to do" in every_title(body)
        assert "Finished" not in every_title(body)

    async def test_clearing_an_empty_done_is_zero_and_not_an_error(
        self, client: AsyncClient
    ) -> None:
        """Zero is a real answer.

        It means the view was already empty, which is different from the
        button not working — and the screen says which.
        """
        me = await person(client)

        cleared = await client.post("/v1/obligations/clear-done", headers=auth_headers(me))

        assert cleared.status_code == 200
        assert cleared.json()["cleared"] == 0

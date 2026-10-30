"""The never-record list, and the counterparty on a call recording.

Both are the server half of promises the phone makes at the moment of a call,
so the properties tested are the ones a wrong answer would break a promise
with: the list is the owner's alone, opting out twice is one row, and a stale
account link degrades to text rather than failing the recording.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, register

pytestmark = pytest.mark.integration


async def optouts(client: AsyncClient, session: dict[str, Any]) -> list[dict[str, Any]]:
    response = await client.get("/v1/contacts/call-optouts", headers=auth_headers(session))
    assert response.status_code == 200, response.text
    return response.json()["optouts"]  # type: ignore[no-any-return]


class TestNeverRecord:
    async def test_opting_out_normalises_and_lists(self, client: AsyncClient) -> None:
        me = await register(client, email="optout-a@example.com", display_name="A")

        created = await client.post(
            "/v1/contacts/call-optouts",
            json={"number": "+91 98765-43210", "label": "Hari (lawyer)"},
            headers=auth_headers(me),
        )
        assert created.status_code == 201, created.text
        assert created.json()["number"] == "+919876543210"

        rows = await optouts(client, me)
        assert [r["number"] for r in rows] == ["+919876543210"]
        assert rows[0]["label"] == "Hari (lawyer)"

    async def test_twice_is_emphasis_not_a_second_row(self, client: AsyncClient) -> None:
        me = await register(client, email="optout-b@example.com", display_name="B")
        headers = auth_headers(me)

        first = await client.post(
            "/v1/contacts/call-optouts",
            json={"number": "9876543210", "label": "Old name"},
            headers=headers,
        )
        second = await client.post(
            "/v1/contacts/call-optouts",
            json={"number": "98 76 54 32 10", "label": "New name"},
            headers=headers,
        )
        assert second.status_code == 201

        rows = await optouts(client, me)
        assert len(rows) == 1
        # Same row — nothing referencing the id dangles — with the label
        # refreshed, because the phone book may have renamed them since.
        assert rows[0]["id"] == first.json()["id"]
        assert rows[0]["label"] == "New name"

    async def test_the_list_is_the_owners_alone(self, client: AsyncClient) -> None:
        mine = await register(client, email="optout-c@example.com", display_name="C")
        theirs = await register(client, email="optout-d@example.com", display_name="D")

        made = await client.post(
            "/v1/contacts/call-optouts",
            json={"number": "+919876543210"},
            headers=auth_headers(mine),
        )
        assert await optouts(client, theirs) == []

        # Deleting across the boundary is a 404, not a 403: whether a row
        # exists on somebody else's list is also not theirs to learn.
        refused = await client.delete(
            f"/v1/contacts/call-optouts/{made.json()['id']}",
            headers=auth_headers(theirs),
        )
        assert refused.status_code == 404
        assert len(await optouts(client, mine)) == 1

    async def test_allowing_again_deletes(self, client: AsyncClient) -> None:
        me = await register(client, email="optout-e@example.com", display_name="E")
        headers = auth_headers(me)
        made = await client.post(
            "/v1/contacts/call-optouts", json={"number": "9876543210"}, headers=headers
        )

        gone = await client.delete(
            f"/v1/contacts/call-optouts/{made.json()['id']}", headers=headers
        )
        assert gone.status_code == 204
        assert await optouts(client, me) == []

    async def test_not_a_number_is_refused(self, client: AsyncClient) -> None:
        me = await register(client, email="optout-f@example.com", display_name="F")
        refused = await client.post(
            "/v1/contacts/call-optouts",
            json={"number": "ext."},
            headers=auth_headers(me),
        )
        assert refused.status_code == 422


class TestCallCounterparty:
    async def start(
        self, client: AsyncClient, session: dict[str, Any], **extra: Any
    ) -> dict[str, Any]:
        response = await client.post(
            "/v1/recordings",
            json={
                "kind": "call",
                "title": "Call with Hari",
                "language": "en-IN",
                "mime_type": "audio/mp4",
                "size_bytes": 1024,
                **extra,
            },
            headers=auth_headers(session),
        )
        assert response.status_code == 201, response.text
        return response.json()["recording"]  # type: ignore[no-any-return]

    async def test_a_call_carries_its_counterparty(self, client: AsyncClient) -> None:
        me = await register(client, email="cp-a@example.com", display_name="Me")
        hari = await register(client, email="cp-hari@example.com", display_name="Hari")

        recording = await self.start(
            client,
            me,
            counterparty_text="Hari",
            contact_user_id=hari["user"]["id"],
        )
        assert recording["counterparty_text"] == "Hari"
        assert recording["contact_user_id"] == hari["user"]["id"]

    async def test_a_stale_account_link_degrades_to_the_text(self, client: AsyncClient) -> None:
        """The client's idea of who has an account can be stale, and a 500
        for an honest mistake would fail the recording itself. The ladder
        rule from the phone applies here too: less information, never a
        failure."""
        me = await register(client, email="cp-b@example.com", display_name="Me")

        recording = await self.start(
            client,
            me,
            counterparty_text="+919876543210",
            contact_user_id="01JUNKJUNKJUNKJUNKJUNKJUNK",
        )
        assert recording["counterparty_text"] == "+919876543210"
        assert recording["contact_user_id"] is None

    async def test_a_meeting_has_neither_and_that_is_null_not_empty(
        self, client: AsyncClient
    ) -> None:
        me = await register(client, email="cp-c@example.com", display_name="Me")
        recording = await self.start(client, me, kind="meeting", title="Standup")
        assert recording["contact_user_id"] is None
        assert recording["counterparty_text"] is None

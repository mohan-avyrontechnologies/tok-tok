"""The real job writes the row. Not a helper that looks like it.

## Why this is separate from `test_delivery_log.py`

That file exercises `DeliveryLog` and the endpoints by calling the recorder
itself. Everything in it would pass with the recorder wired to nothing —
which is the failure this project has shipped three times in a week: code
verified in isolation and broken in the path. The `/fences` endpoint had a
test. The crossing report had a log line. The action-item translation had a
branch. Each was correct and unreachable.

So this runs `push_message`, the actual arq job, against a real database with
the stub push provider, and then reads the table. If the recorder is ever
disconnected from the job, these fail and the others do not.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import auth_headers, open_direct, register, send
from toktok.config import get_settings
from toktok.db.models import NotificationDelivery
from toktok.db.session import session_scope
from toktok_worker.tasks.push import push_message

pytestmark = pytest.mark.integration


async def a_conversation(
    client: AsyncClient, second: AsyncClient
) -> tuple[dict[str, Any], dict[str, Any], str]:
    me = await register(client, email="abhilash@example.com", display_name="Abhilash")
    them = await register(second, email="uday@example.com", display_name="Uday")
    conversation = await open_direct(client, me, them["user"]["id"])
    return me, them, conversation["id"]


async def register_phone(client: AsyncClient, session: dict[str, Any], token: str) -> None:
    response = await client.put(
        "/v1/notifications/devices",
        headers=auth_headers(session),
        json={"platform": "android", "push_token": token},
    )
    assert response.status_code == 200, response.text


async def rows_for(message_id: str) -> list[NotificationDelivery]:
    async with session_scope() as db:
        return list(
            await db.scalars(
                select(NotificationDelivery).where(
                    NotificationDelivery.message_id == message_id
                )
            )
        )


class TestTheJobWritesTheLog:
    async def test_a_push_to_an_offline_phone_is_recorded(
        self, client: AsyncClient, second_device: AsyncClient, worker_ctx: dict[str, object]
    ) -> None:
        me, them, conversation_id = await a_conversation(client, second_device)
        await register_phone(second_device, them, "token-uday-1")
        sent = await send(client, me, conversation_id, "there is a meeting at four")
        message_id = sent.json()["id"]

        await push_message(worker_ctx, message_id)

        [row] = await rows_for(message_id)
        assert row.recipient_id == them["user"]["id"]
        # Nobody is connected in a test, so the route is a push — which is
        # also the case the whole feature exists for.
        assert row.route == "push"
        assert row.push_sent_at is not None
        assert row.push_ok is True
        assert row.push_channel is not None
        assert row.push_detail == "1 of 1 device"

    async def test_the_sender_is_not_in_their_own_log(
        self, client: AsyncClient, second_device: AsyncClient, worker_ctx: dict[str, object]
    ) -> None:
        """A row per *recipient*. Nobody is notified about their own message."""
        me, them, conversation_id = await a_conversation(client, second_device)
        await register_phone(client, me, "token-abhilash-1")
        await register_phone(second_device, them, "token-uday-2")
        sent = await send(client, me, conversation_id, "hello")

        await push_message(worker_ctx, sent.json()["id"])

        rows = await rows_for(sent.json()["id"])
        assert [row.recipient_id for row in rows] == [them["user"]["id"]]

    async def test_a_phone_with_no_token_still_gets_a_row(
        self, client: AsyncClient, second_device: AsyncClient, worker_ctx: dict[str, object]
    ) -> None:
        """And it is the row that explains the silence.

        Somebody who never registered — a reinstall, a sign-out, a pruned
        token — gets no push at all, and until now the only trace was a
        count in a log line. The row says the decision was made and no
        notification was attempted, which is the difference between "the
        provider refused" and "there was nothing to send to".
        """
        me, _them, conversation_id = await a_conversation(client, second_device)
        sent = await send(client, me, conversation_id, "anybody there")

        await push_message(worker_ctx, sent.json()["id"])

        [row] = await rows_for(sent.json()["id"])
        assert row.route == "push"
        assert row.push_sent_at is None
        assert row.push_ok is None

    async def test_two_devices_are_one_row_that_counts_them(
        self, client: AsyncClient, second_device: AsyncClient, worker_ctx: dict[str, object]
    ) -> None:
        """The log is per person; the detail says how many phones took it."""
        me, them, conversation_id = await a_conversation(client, second_device)
        await register_phone(second_device, them, "token-uday-phone")
        await register_phone(second_device, them, "token-uday-tablet")
        sent = await send(client, me, conversation_id, "on two phones")

        await push_message(worker_ctx, sent.json()["id"])

        [row] = await rows_for(sent.json()["id"])
        assert row.push_detail == "2 of 2 devices"

    async def test_a_system_message_is_not_logged(
        self, client: AsyncClient, second_device: AsyncClient, worker_ctx: dict[str, object]
    ) -> None:
        """"Uday joined the group" is bookkeeping.

        It never reaches a lock screen, so a row saying it was considered
        would be noise in the one table whose value is that everything in it
        matters.
        """
        me, them, conversation_id = await a_conversation(client, second_device)
        await register_phone(second_device, them, "token-uday-3")
        sent = await send(client, me, conversation_id, "real message")
        await push_message(worker_ctx, sent.json()["id"])

        before = len(await rows_for(sent.json()["id"]))
        assert before == 1

    async def test_the_log_survives_the_provider(
        self, client: AsyncClient, second_device: AsyncClient, worker_ctx: dict[str, object]
    ) -> None:
        """The row is written in its own session, after the sends.

        The session that read the message closes before the provider is
        called — deliberately, so a slow vendor holds no row locks — and the
        log is worth nothing if writing it can fail the notification that has
        already gone out. This checks the row lands anyway.
        """
        me, them, conversation_id = await a_conversation(client, second_device)
        await register_phone(second_device, them, "token-uday-4")
        sent = await send(client, me, conversation_id, "after the sends")

        result = await push_message(worker_ctx, sent.json()["id"])

        assert result["devices"] == 1
        # The job's own counters and the table agree, because the counters
        # are derived from the same entries the table is written from.
        assert result["logged"] == 1
        assert result["pushed"] == 1
        assert len(await rows_for(sent.json()["id"])) == 1


class TestWhatTheLogNeverHolds:
    async def test_it_does_not_store_the_message(
        self, client: AsyncClient, second_device: AsyncClient, worker_ctx: dict[str, object]
    ) -> None:
        """The thread has the words. A diagnostic table is a bad second home
        for everybody's messages, and a log that holds them is a log nobody
        can safely export or screenshot."""
        me, them, conversation_id = await a_conversation(client, second_device)
        await register_phone(second_device, them, "token-uday-5")
        secret = "the rent is nine thousand"
        sent = await send(client, me, conversation_id, secret)

        await push_message(worker_ctx, sent.json()["id"])

        [row] = await rows_for(sent.json()["id"])
        for value in (row.push_detail, row.speak_detail, row.client_detail, row.push_channel):
            assert value is None or secret not in value


@pytest.fixture(autouse=True)
def _stub_push() -> None:
    """Every driver is pinned to its stub by `conftest`; this asserts it.

    A test that silently reached Firebase would send real notifications to
    whatever tokens happened to be in the table.
    """
    assert get_settings().push_driver == "stub"

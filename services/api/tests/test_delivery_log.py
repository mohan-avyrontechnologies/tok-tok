"""Why a message made a sound, or did not — recorded rather than inferred.

## Why this exists at all

Five investigations into "it was silent" and "it was late" began by plugging
a phone into a laptop and reading a logcat. Three of them ended somewhere
nobody had looked: a route that returned 404 for everybody, a background task
that could not authenticate, a permission that was never requested. The
reason each took so long is that the path has six places to fail and left no
evidence at any of them.

So the path records itself, one row per person per message, and these pin the
properties that make the row trustworthy:

- a provider that refuses is distinguishable from a provider that was never
  called, and both from a phone that was online and needed no push;
- latency is measured against the phone's own clock *rate* rather than its
  absolute setting, because a phone two minutes out would otherwise report a
  two-minute delivery;
- a closed-app delivery keeps a null receipt for ever, and that is the
  honest value rather than a failure.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import auth_headers, open_direct, register, send
from toktok.db.models import NotificationDelivery
from toktok.db.session import session_scope
from toktok.modules.notifications.router import LATE_AFTER_MS
from toktok_worker.tasks.delivery_log import RETENTION, DeliveryLog, _detail

pytestmark = pytest.mark.integration


async def two_people(
    client: AsyncClient, second: AsyncClient
) -> tuple[dict[str, Any], dict[str, Any], str]:
    me = await register(client, email="abhilash@example.com", display_name="Abhilash")
    them = await register(second, email="uday@example.com", display_name="Uday")
    conversation = await open_direct(client, me, them["user"]["id"])
    return me, them, conversation["id"]


async def a_logged_message(
    client: AsyncClient,
    second: AsyncClient,
    *,
    route: str = "push",
    channel: str | None = "messages-v1",
    delivered: int = 1,
    attempted: int = 1,
    invalid: int = 0,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    """A real message, with a delivery row written as the worker would."""
    me, them, conversation_id = await two_people(client, second)
    sent = await send(client, me, conversation_id, "there is a meeting at four")
    message_id = sent.json()["id"]

    async with session_scope() as db:
        log = DeliveryLog(message_id=message_id)
        log.decided(
            them["user"]["id"],
            route=route,
            category="work",
            addressed=True,
            announced=True,
            classified_at=dt.datetime.now(dt.UTC),
        )
        if route == "push":
            log.pushed(
                them["user"]["id"],
                channel=channel,
                delivered=delivered,
                attempted=attempted,
                invalid=invalid,
                at=dt.datetime.now(dt.UTC),
            )
        await log.write(db)

    return me, them, message_id


class TestOneQueryAnswersIt:
    async def test_the_whole_path_is_readable_for_one_message(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        _me, them, message_id = await a_logged_message(client, second_device)

        response = await second_device.get(
            "/v1/notifications/deliveries",
            params={"message_id": message_id},
            headers=auth_headers(them),
        )

        assert response.status_code == 200, response.text
        [row] = response.json()["deliveries"]
        assert row["route"] == "push"
        assert row["category"] == "work"
        assert row["announced"] is True
        assert row["push_channel"] == "messages-v1"
        assert row["push_ok"] is True
        assert row["push_sent_at"] is not None
        # Nothing has reported receipt, so nothing claims one.
        assert row["received_at"] is None
        assert row["latency_ms"] is None
        assert row["late"] is False

    async def test_a_refusal_keeps_the_provider_s_own_answer(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """"0 of 1" and "0 of 1, 1 token rejected" are different problems.

        A rejected token is a reinstall or a sign-out and the fix is for the
        phone to register again. A failed call with nothing rejected is the
        provider and the fix is to wait. A boolean loses both.
        """
        _me, them, message_id = await a_logged_message(
            client, second_device, delivered=0, attempted=1, invalid=1
        )

        response = await second_device.get(
            "/v1/notifications/deliveries",
            params={"message_id": message_id},
            headers=auth_headers(them),
        )

        [row] = response.json()["deliveries"]
        assert row["push_ok"] is False
        assert "rejected" in row["push_detail"]

    async def test_an_online_phone_shows_as_socket_with_no_push(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The most common explanation for an unexplained silence.

        A phone the server believed was online gets no push at all — and if
        the app was in fact asleep, the message arrives when it next opens
        and looks late by however long that was. This row says "socket" and
        answers it in one line.
        """
        _me, them, message_id = await a_logged_message(client, second_device, route="socket")

        response = await second_device.get(
            "/v1/notifications/deliveries",
            params={"message_id": message_id},
            headers=auth_headers(them),
        )

        [row] = response.json()["deliveries"]
        assert row["route"] == "socket"
        assert row["push_sent_at"] is None
        assert row["push_ok"] is None

    async def test_the_log_is_mine_alone(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Somebody else's delivery describes a phone I do not hold."""
        me, _them, message_id = await a_logged_message(client, second_device)

        response = await client.get(
            "/v1/notifications/deliveries",
            params={"message_id": message_id},
            headers=auth_headers(me),
        )

        assert response.json()["deliveries"] == []


class TestWhatThePhoneReports:
    async def test_a_receipt_completes_the_row(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        _me, them, message_id = await a_logged_message(client, second_device)

        receipt = await second_device.post(
            "/v1/notifications/receipts",
            headers=auth_headers(them),
            json={"message_id": message_id, "age_ms": 400, "detail": "spoke: Telugu voice"},
        )

        assert receipt.status_code == 204, receipt.text
        response = await second_device.get(
            "/v1/notifications/deliveries",
            params={"message_id": message_id},
            headers=auth_headers(them),
        )
        [row] = response.json()["deliveries"]
        assert row["received_at"] is not None
        assert row["client_detail"] == "spoke: Telugu voice"
        assert row["latency_ms"] is not None
        assert row["late"] is False

    async def test_latency_uses_the_age_rather_than_the_phone_s_clock(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """A phone two minutes out must not report a two-minute delivery.

        `age_ms` is the gap between two readings of the same clock, which is
        sound whatever that clock is set to. An instant would not be.
        """
        _me, them, message_id = await a_logged_message(client, second_device)

        await second_device.post(
            "/v1/notifications/receipts",
            headers=auth_headers(them),
            json={"message_id": message_id, "age_ms": 30_000},
        )

        response = await second_device.get(
            "/v1/notifications/deliveries",
            params={"message_id": message_id},
            headers=auth_headers(them),
        )
        [row] = response.json()["deliveries"]
        # Thirty seconds ago, so the receipt is *earlier* than now and the
        # latency is smaller than the wall-clock gap, not larger.
        assert row["latency_ms"] < 30_000

    async def test_a_late_delivery_is_marked(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Ten seconds against a path measured at a fifth of one second.

        Not a threshold to tune — twenty times the normal case. The
        fifteen-second delays reported in this project turned out to be a
        thread that never refetched rather than slow delivery, and this is
        what would have said so on the first report instead of the fifth.
        """
        _me, them, message_id = await a_logged_message(client, second_device)

        async with session_scope() as db:
            row = await db.scalar(
                select(NotificationDelivery).where(
                    NotificationDelivery.message_id == message_id
                )
            )
            assert row is not None
            # The message is dated now; pretend the phone got it much later.
            row.received_at = dt.datetime.now(dt.UTC) + dt.timedelta(seconds=40)
            row.latency_ms = 40_000

        response = await second_device.get(
            "/v1/notifications/deliveries",
            params={"message_id": message_id},
            headers=auth_headers(them),
        )
        [row_out] = response.json()["deliveries"]
        assert row_out["late"] is True
        assert response.json()["late_after_ms"] == LATE_AFTER_MS

    async def test_the_first_receipt_wins(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Delivered, then tapped. The arrival is the interesting instant."""
        _me, them, message_id = await a_logged_message(client, second_device)

        await second_device.post(
            "/v1/notifications/receipts",
            headers=auth_headers(them),
            json={"message_id": message_id, "detail": "shown"},
        )
        await second_device.post(
            "/v1/notifications/receipts",
            headers=auth_headers(them),
            json={"message_id": message_id, "detail": "tapped"},
        )

        response = await second_device.get(
            "/v1/notifications/deliveries",
            params={"message_id": message_id},
            headers=auth_headers(them),
        )
        assert response.json()["deliveries"][0]["client_detail"] == "shown"

    async def test_a_receipt_for_a_message_with_no_row_is_not_an_error(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """A push can beat its own log. The provider is fast.

        Refusing here would make the phone look wrong for being quick, and
        would put an error in front of somebody for a report they were right
        to send.
        """
        me, them, conversation_id = await two_people(client, second_device)
        sent = await send(client, me, conversation_id, "hello")

        receipt = await second_device.post(
            "/v1/notifications/receipts",
            headers=auth_headers(them),
            json={"message_id": sent.json()["id"], "detail": "shown"},
        )

        assert receipt.status_code == 204

    async def test_somebody_cannot_report_a_receipt_for_another_person(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The row is found by (message, me). There is no other way in."""
        me, _them, message_id = await a_logged_message(client, second_device)

        await client.post(
            "/v1/notifications/receipts",
            headers=auth_headers(me),
            json={"message_id": message_id, "detail": "not mine to say"},
        )

        async with session_scope() as db:
            row = await db.scalar(
                select(NotificationDelivery).where(
                    NotificationDelivery.message_id == message_id
                )
            )
            assert row is not None
            assert row.received_at is None
            assert row.client_detail is None


class TestTheDetailSentence:
    """Read by a person, so it says what to do rather than what failed."""

    def test_it_counts_devices(self) -> None:
        assert _detail(1, 1, 0) == "1 of 1 device"
        assert _detail(2, 3, 0) == "2 of 3 devices"

    def test_it_names_a_rejected_token(self) -> None:
        assert _detail(0, 1, 1) == "0 of 1 device, 1 token rejected"

    def test_a_failure_with_nothing_rejected_reads_differently(self) -> None:
        # The provider failed the call. Different problem, different fix.
        assert _detail(0, 1, 0) == "0 of 1 device"


class TestRetention:
    async def test_old_rows_are_trimmed_by_the_writer(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The rule lives beside the only thing that writes the table.

        A diagnostic log that grows for ever becomes a cost nobody chose, and
        a retention sweep in another file is a rule the writer's reader
        cannot see.
        """
        _me, them, message_id = await a_logged_message(client, second_device)
        cutoff = dt.datetime.now(dt.UTC) - RETENTION

        async with session_scope() as db:
            row = await db.scalar(
                select(NotificationDelivery).where(
                    NotificationDelivery.message_id == message_id
                )
            )
            assert row is not None
            aged = row.id
            row.created_at = dt.datetime.now(dt.UTC) - dt.timedelta(days=30)

        # Any later write trims it, whoever that write is about.
        async with session_scope() as db:
            log = DeliveryLog(message_id=message_id)
            log.decided(
                them["user"]["id"],
                route="push",
                category=None,
                addressed=False,
                announced=False,
                classified_at=None,
            )
            await log.write(db)

        async with session_scope() as db:
            assert await db.get(NotificationDelivery, aged) is None
            remaining = list(
                await db.scalars(
                    select(NotificationDelivery.created_at).where(
                        NotificationDelivery.created_at < cutoff
                    )
                )
            )
            assert remaining == []

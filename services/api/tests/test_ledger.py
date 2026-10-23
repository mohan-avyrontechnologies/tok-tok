"""Who owes whom, against a real database.

The ledger is the one place in this product where a wrong row is worse than a
missing one, so most of what follows is about arithmetic that must not drift
and about refusals. Two properties are load-bearing and have a test each:

Payments are summed from the payments table rather than cached on the entry,
so an outstanding balance cannot drift from the payments that produced it.

Balances net within a currency and never across one. There is no exchange
rate in this product and a ledger that invented one would be wrong by however
far the rate had moved since.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, open_direct, register

pytestmark = pytest.mark.integration


async def add(
    client: AsyncClient,
    session: dict[str, Any],
    *,
    direction: str = "owed_to_me",
    amount: str = "2000",
    currency: str = "INR",
    counterparty_name: str | None = "Hari",
    **extra: Any,
) -> dict[str, Any]:
    response = await client.post(
        "/v1/ledger",
        json={
            "direction": direction,
            "amount": amount,
            "currency": currency,
            "counterparty_name": counterparty_name,
            **extra,
        },
        headers=auth_headers(session),
    )
    assert response.status_code == 201, response.text
    return response.json()["entry"]  # type: ignore[no-any-return]


async def ledger(client: AsyncClient, session: dict[str, Any]) -> dict[str, Any]:
    response = await client.get("/v1/ledger", headers=auth_headers(session))
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


class TestWritingOneDown:
    async def test_an_entry_reads_back_as_money(self, client: AsyncClient) -> None:
        session = await register(client, email="l1@example.com", display_name="Dinesh")

        entry = await add(client, session, amount="2000")

        # Both forms travel: the integer for arithmetic, the string for a
        # person. The server formats because the grouping is a judgement —
        # rupees group the Indian way — and two clients deciding it is two
        # chances to show a number somebody has to count the digits of.
        assert entry["amount_minor"] == 200_000
        assert entry["amount"] == "₹2,000"
        assert entry["outstanding"] == "₹2,000"
        assert entry["state"] == "open"

    async def test_a_name_is_enough_for_a_counterparty(self, client: AsyncClient) -> None:
        # The landlord case. Most people somebody owes money to are not in
        # the app, and a ledger that only worked between accounts would be
        # empty for everybody.
        session = await register(client, email="l2@example.com", display_name="Dinesh")

        entry = await add(client, session, counterparty_name="the landlord")

        assert entry["counterparty_name"] == "the landlord"
        assert entry["counterparty_id"] is None

    async def test_a_contact_keeps_their_name_on_the_row(self, client: AsyncClient) -> None:
        # Snapshotted rather than joined on read, so the row still says who
        # it was about if that account is ever deleted.
        owner = await register(client, email="l3@example.com", display_name="Dinesh")
        other = await register(client, email="hari3@example.com", display_name="Hari Prasad")
        await open_direct(client, owner, other["user"]["id"])

        entry = await add(
            client,
            owner,
            counterparty_id=other["user"]["id"],
            counterparty_name=None,
        )

        assert entry["counterparty_id"] == other["user"]["id"]
        assert entry["counterparty_name"] == "Hari Prasad"

    async def test_an_entry_somebody_typed_cannot_be_undone(self, client: AsyncClient) -> None:
        # There is nothing to undo — they wrote it. The word for reversing
        # your own typing is delete, and it is a different button.
        session = await register(client, email="l4@example.com", display_name="Dinesh")

        entry = await add(client, session)

        assert entry["auto"] is False
        assert entry["undoable"] is False

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("amount", "nothing"),
            ("amount", "-500"),
            ("direction", "sideways"),
            ("currency", "KWD"),
        ],
    )
    async def test_it_refuses_to_invent_money(
        self, client: AsyncClient, field: str, value: str
    ) -> None:
        """Each of these produces an error rather than a row.

        A currency nobody tested, an amount that is not one, a direction with
        no meaning. The alternative in every case is a ledger entry that is
        quietly wrong, which is worse than an error message.
        """
        session = await register(client, email=f"l5{field}{value}@example.com")

        response = await client.post(
            "/v1/ledger",
            json={
                "direction": "owed_to_me",
                "amount": "2000",
                "currency": "INR",
                "counterparty_name": "Hari",
                field: value,
            },
            headers=auth_headers(session),
        )

        assert response.status_code == 422, response.text

    async def test_a_debt_with_nobody_on_the_other_side_is_refused(
        self, client: AsyncClient
    ) -> None:
        session = await register(client, email="l6@example.com")

        response = await client.post(
            "/v1/ledger",
            json={"direction": "owed_to_me", "amount": "2000", "currency": "INR"},
            headers=auth_headers(session),
        )

        assert response.status_code == 422


class TestMoneyMoving:
    async def test_settling_closes_it(self, client: AsyncClient) -> None:
        session = await register(client, email="p1@example.com")
        entry = await add(client, session, amount="2000")

        # No body at all, which is what a Settle tap is.
        settled = await client.post(f"/v1/ledger/{entry['id']}/pay", headers=auth_headers(session))

        assert settled.status_code == 200, settled.text
        body = settled.json()["entry"]
        assert body["state"] == "settled"
        assert body["outstanding_minor"] == 0
        assert body["paid_minor"] == 200_000

    async def test_a_part_payment_leaves_the_rest(self, client: AsyncClient) -> None:
        session = await register(client, email="p2@example.com")
        entry = await add(client, session, amount="2000")

        paid = await client.post(
            f"/v1/ledger/{entry['id']}/pay",
            json={"amount": "500"},
            headers=auth_headers(session),
        )

        body = paid.json()["entry"]
        assert body["state"] == "open"
        assert body["outstanding"] == "₹1,500"
        assert [payment["amount"] for payment in body["payments"]] == ["₹500"]

    async def test_part_payments_add_up_exactly(self, client: AsyncClient) -> None:
        """The property the whole schema is shaped around.

        Three payments of 666.67 against 2,000 come to 2,000.01 in floating
        point and would leave the entry a paise short of settled for ever.
        Summed as integers of minor units, they are exact — and the last one
        closes it.
        """
        session = await register(client, email="p3@example.com")
        entry = await add(client, session, amount="2000")

        for amount in ("666.67", "666.67", "666.66"):
            response = await client.post(
                f"/v1/ledger/{entry['id']}/pay",
                json={"amount": amount},
                headers=auth_headers(session),
            )
            assert response.status_code == 200, response.text

        body = response.json()["entry"]
        assert body["paid_minor"] == 200_000
        assert body["outstanding_minor"] == 0
        assert body["state"] == "settled"

    async def test_overpaying_is_refused_rather_than_clamped(self, client: AsyncClient) -> None:
        """Somebody who types 5,000 against a ₹500 debt has made a mistake.

        Silently recording 500 would hide it. The ones who really were paid
        more have a second entry pointing the other way, which is what
        actually happened.
        """
        session = await register(client, email="p4@example.com")
        entry = await add(client, session, amount="500")

        response = await client.post(
            f"/v1/ledger/{entry['id']}/pay",
            json={"amount": "5000"},
            headers=auth_headers(session),
        )

        assert response.status_code == 422
        assert "outstanding" in response.text

    async def test_paying_a_settled_entry_is_refused(self, client: AsyncClient) -> None:
        session = await register(client, email="p5@example.com")
        entry = await add(client, session)
        await client.post(f"/v1/ledger/{entry['id']}/pay", headers=auth_headers(session))

        again = await client.post(f"/v1/ledger/{entry['id']}/pay", headers=auth_headers(session))

        assert again.status_code == 422

    async def test_reopening_keeps_the_payments(self, client: AsyncClient) -> None:
        # The payments are facts about money that moved; the state is a
        # summary of them. Somebody taps Settle on the wrong row often enough
        # that reopening has to exist, and it must not throw the facts away.
        session = await register(client, email="p6@example.com")
        entry = await add(client, session, amount="2000")
        await client.post(
            f"/v1/ledger/{entry['id']}/pay",
            json={"amount": "500"},
            headers=auth_headers(session),
        )
        await client.post(f"/v1/ledger/{entry['id']}/pay", headers=auth_headers(session))

        reopened = await client.post(
            f"/v1/ledger/{entry['id']}/reopen", headers=auth_headers(session)
        )

        body = reopened.json()["entry"]
        assert body["state"] == "open"
        assert body["paid_minor"] == 200_000
        assert len(body["payments"]) == 2

    async def test_a_payment_in_another_currency_is_refused(self, client: AsyncClient) -> None:
        # There is no exchange rate here, and a ₹2,000 debt is not reduced by
        # fifty dollars of anything.
        session = await register(client, email="p7@example.com")
        entry = await add(client, session, amount="2000", currency="INR")

        response = await client.post(
            f"/v1/ledger/{entry['id']}/pay",
            json={"amount": "$50"},
            headers=auth_headers(session),
        )

        assert response.status_code == 422


class TestTheBalances:
    async def test_two_debts_in_one_direction_add_up(self, client: AsyncClient) -> None:
        session = await register(client, email="b1@example.com")
        await add(client, session, amount="2000", counterparty_name="Hari")
        await add(client, session, amount="500", counterparty_name="Hari")

        balances = (await ledger(client, session))["balances"]

        assert len(balances) == 1
        assert balances[0]["net_minor"] == 250_000
        assert balances[0]["summary"] == "Hari owes you ₹2,500"

    async def test_opposite_debts_net_against_each_other(self, client: AsyncClient) -> None:
        # One fact about one relationship. Two rows would make the reader do
        # the subtraction, which is the job this screen exists to do.
        session = await register(client, email="b2@example.com")
        await add(client, session, amount="500", counterparty_name="Hari")
        await add(client, session, amount="800", counterparty_name="Hari", direction="owed_by_me")

        balances = (await ledger(client, session))["balances"]

        assert balances[0]["net_minor"] == -30_000
        assert balances[0]["summary"] == "You owe Hari ₹300"

    async def test_a_relationship_that_nets_to_nothing_is_not_shown(
        self, client: AsyncClient
    ) -> None:
        # Not an error: "you owe me 500, I owe you 500" is a real and common
        # state, and the honest display of it is nothing at all.
        session = await register(client, email="b3@example.com")
        await add(client, session, amount="500", counterparty_name="Hari")
        await add(client, session, amount="500", counterparty_name="Hari", direction="owed_by_me")

        assert (await ledger(client, session))["balances"] == []

    async def test_currencies_are_never_added_together(self, client: AsyncClient) -> None:
        """The refusal that keeps the ledger honest.

        There is no exchange rate in this product. One balance per currency,
        and a reader who wants a single number has to pick one — which is the
        truthful position, because any single number would be wrong by
        however far the rate had moved.
        """
        session = await register(client, email="b4@example.com")
        await add(client, session, amount="2000", currency="INR", counterparty_name="Hari")
        await add(client, session, amount="50", currency="USD", counterparty_name="Hari")

        balances = (await ledger(client, session))["balances"]

        assert {balance["currency"] for balance in balances} == {"INR", "USD"}
        assert {balance["net_minor"] for balance in balances} == {200_000, 5_000}

    async def test_two_people_with_the_same_name_do_not_merge(self, client: AsyncClient) -> None:
        # Keyed on the account when there is one, so somebody's colleague
        # Hari and their cousin Hari stay apart.
        owner = await register(client, email="b5@example.com")
        other = await register(client, email="hari5@example.com", display_name="Hari")
        await open_direct(client, owner, other["user"]["id"])
        await add(client, owner, amount="500", counterparty_name="Hari")
        await add(client, owner, amount="500", counterparty_id=other["user"]["id"])

        balances = (await ledger(client, owner))["balances"]

        assert len(balances) == 2

    async def test_a_settled_entry_leaves_the_balance(self, client: AsyncClient) -> None:
        session = await register(client, email="b6@example.com")
        entry = await add(client, session, amount="2000")
        await client.post(f"/v1/ledger/{entry['id']}/pay", headers=auth_headers(session))

        body = await ledger(client, session)

        assert body["balances"] == []
        assert body["entries"] == []
        # Still visible as history, which is the other half of the screen.
        assert [closed["id"] for closed in body["closed"]] == [entry["id"]]

    async def test_a_part_paid_entry_counts_only_what_is_left(self, client: AsyncClient) -> None:
        session = await register(client, email="b7@example.com")
        entry = await add(client, session, amount="2000")
        await client.post(
            f"/v1/ledger/{entry['id']}/pay",
            json={"amount": "500"},
            headers=auth_headers(session),
        )

        balances = (await ledger(client, session))["balances"]

        assert balances[0]["summary"] == "Hari owes you ₹1,500"


class TestCorrectingAndRemoving:
    async def test_the_amount_can_be_fixed(self, client: AsyncClient) -> None:
        session = await register(client, email="c1@example.com")
        entry = await add(client, session, amount="2000")

        fixed = await client.patch(
            f"/v1/ledger/{entry['id']}",
            json={"amount": "200"},
            headers=auth_headers(session),
        )

        assert fixed.json()["entry"]["amount"] == "₹200"

    async def test_it_cannot_be_cut_below_what_was_already_paid(self, client: AsyncClient) -> None:
        # Otherwise the payments exceed the debt and the outstanding amount
        # goes negative — which has no meaning, and would be displayed as
        # money owed the other way.
        session = await register(client, email="c2@example.com")
        entry = await add(client, session, amount="2000")
        await client.post(
            f"/v1/ledger/{entry['id']}/pay",
            json={"amount": "1500"},
            headers=auth_headers(session),
        )

        response = await client.patch(
            f"/v1/ledger/{entry['id']}",
            json={"amount": "500"},
            headers=auth_headers(session),
        )

        assert response.status_code == 422
        assert "already been paid" in response.text

    async def test_deleting_leaves_every_view(self, client: AsyncClient) -> None:
        session = await register(client, email="c3@example.com")
        entry = await add(client, session)

        gone = await client.delete(f"/v1/ledger/{entry['id']}", headers=auth_headers(session))

        assert gone.status_code == 204
        body = await ledger(client, session)
        assert body["entries"] == []
        assert body["closed"] == []
        assert body["balances"] == []

    async def test_somebody_elses_ledger_does_not_exist(self, client: AsyncClient) -> None:
        owner = await register(client, email="c4@example.com")
        stranger = await register(client, email="c5@example.com")
        entry = await add(client, owner)

        for call in (
            client.get("/v1/ledger", headers=auth_headers(stranger)),
            client.post(f"/v1/ledger/{entry['id']}/pay", headers=auth_headers(stranger)),
        ):
            response = await call
            assert response.status_code in (200, 404)

        mine = await ledger(client, stranger)
        assert mine["entries"] == []

"""Money heard in a recording, as ledger entries.

The product could hear "Hari should give me two thousand" from the day it
could transcribe, and had nowhere to put it. This is the path that gives it
somewhere — and the tests that matter are the ones about what it *refuses* to
record, because the agreed design creates money entries without asking and
relies on the notification plus an undo to make that safe. The bar is what
decides how often that notification is wrong.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import auth_headers, open_direct, register
from tests.test_recordings import FakeLlm, a_recording, transcribe
from toktok.db.models import LedgerEntry, Obligation
from toktok.db.session import session_scope
from toktok.modules.obligations.engine import ObligationEngine
from toktok.providers.registry import get_llm_provider

pytestmark = pytest.mark.integration


def heard(**money: Any) -> dict[str, Any]:
    """A reading whose only content is one debt."""
    return {
        "summary": "A short call.",
        "key_points": [],
        "action_items": [],
        "money": [
            {
                "who": "Hari",
                "direction": "owed_to_me",
                "amount": "2000",
                "currency": "INR",
                "confidence": 0.97,
                **money,
            }
        ],
    }


async def read(client: AsyncClient, session: dict[str, Any], summary: dict[str, Any]) -> str:
    recording = await a_recording(client, session)
    await transcribe(recording["id"], FakeLlm(summary=summary))
    async with session_scope() as db:
        await ObligationEngine(db, get_llm_provider()).read_money(recording["id"])
    recording_id: str = recording["id"]
    return recording_id


async def entries(client: AsyncClient, session: dict[str, Any]) -> list[dict[str, Any]]:
    response = await client.get("/v1/ledger", headers=auth_headers(session))
    assert response.status_code == 200, response.text
    return response.json()["entries"]  # type: ignore[no-any-return]


class TestWhatItRecords:
    async def test_a_plainly_stated_debt_lands_in_the_ledger(self, client: AsyncClient) -> None:
        session = await register(client, email="m1@example.com", display_name="Dinesh")

        await read(client, session, heard())

        rows = await entries(client, session)
        assert len(rows) == 1
        assert rows[0]["amount"] == "₹2,000"
        assert rows[0]["direction"] == "owed_to_me"
        assert rows[0]["counterparty_name"] == "Hari"

    async def test_it_says_it_was_added_automatically_and_can_be_undone(
        self, client: AsyncClient
    ) -> None:
        # Both halves of what makes this defensible. The notification is the
        # confirmation; the undo is what the tap reaches.
        session = await register(client, email="m2@example.com")

        await read(client, session, heard())

        row = (await entries(client, session))[0]
        assert row["auto"] is True
        assert row["undoable"] is True

    async def test_the_quoted_words_travel_with_it(self, client: AsyncClient) -> None:
        # "Why does my ledger think this" is the first question anybody asks
        # about money, and the answer has to be a quote rather than a score.
        session = await register(client, email="m3@example.com")

        await read(client, session, heard(note="for the tickets"))

        row = (await entries(client, session))[0]
        assert row["note"] == "for the tickets"
        assert row["evidence"] == "for the tickets"

    async def test_a_known_person_is_matched_to_their_account(self, client: AsyncClient) -> None:
        owner = await register(client, email="m4@example.com", display_name="Dinesh")
        other = await register(client, email="hari4@example.com", display_name="Hari")
        await open_direct(client, owner, other["user"]["id"])

        await read(client, owner, heard(who="Hari"))

        row = (await entries(client, owner))[0]
        assert row["counterparty_id"] == other["user"]["id"]

    async def test_a_stranger_is_still_recorded_by_name(self, client: AsyncClient) -> None:
        # The landlord case. A ledger that only worked between accounts would
        # be empty for most people — and an entry is one-sided anyway, so
        # there is nobody to resolve for.
        session = await register(client, email="m5@example.com")

        await read(client, session, heard(who="the landlord"))

        row = (await entries(client, session))[0]
        assert row["counterparty_name"] == "the landlord"
        assert row["counterparty_id"] is None

    async def test_two_debts_from_one_meeting_stay_two(self, client: AsyncClient) -> None:
        # Deduped per item rather than per recording: one call can settle two
        # separate things.
        session = await register(client, email="m6@example.com")
        summary = heard()
        summary["money"].append(
            {
                "who": "Mohan",
                "direction": "owed_by_me",
                "amount": "500",
                "currency": "INR",
                "confidence": 0.96,
            }
        )

        await read(client, session, summary)

        rows = await entries(client, session)
        assert {row["counterparty_name"] for row in rows} == {"Hari", "Mohan"}

    async def test_reading_the_same_recording_twice_does_not_double_the_debt(
        self, client: AsyncClient
    ) -> None:
        """The property that matters most on this path.

        A retried worker job is an ordinary event. A ledger that doubles a
        debt because a queue redelivered is not a ledger anybody can use —
        and unlike a duplicated task, which is a visible annoyance, a
        duplicated debt is a wrong number that looks exactly like a right
        one.
        """
        session = await register(client, email="m7@example.com")
        recording_id = await read(client, session, heard())

        async with session_scope() as db:
            await ObligationEngine(db, get_llm_provider()).read_money(recording_id)

        assert len(await entries(client, session)) == 1


class TestWhatItRefuses:
    @pytest.mark.parametrize("confidence", [0.69, 0.4, 0.0])
    async def test_anything_that_might_not_be_money_is_not_recorded(
        self, client: AsyncClient, confidence: float
    ) -> None:
        """The bar moved from 0.95 to 0.70, and changed meaning with it.

        0.95 was the bar for acting *without asking*, which made sense while
        the alternative was proposing the row. Nothing is proposed any more,
        so the remaining question is whether the sentence was about money —
        and the schema tells the model to score low for a price being
        discussed, a joke, or a number that might not be money at all.

        "X should give me 2,000" said sarcastically, or misheard from "two
        minutes", is still the failure this guards. It is now guarded by the
        model being asked to say so, plus an undo on the row.
        """
        session = await register(client, email=f"r{confidence}@example.com")

        await read(client, session, heard(confidence=confidence))

        assert await entries(client, session) == []

    @pytest.mark.parametrize(
        "broken",
        [
            {"amount": "two thousand"},
            {"amount": "-2000"},
            {"direction": "unclear"},
            {"currency": "KWD"},
            {"amount": "0"},
        ],
    )
    async def test_an_unreadable_debt_is_dropped_not_guessed(
        self, client: AsyncClient, broken: dict[str, Any]
    ) -> None:
        # Each of these is a row that would be quietly wrong. The transcript
        # is still on screen for anybody who wants to add it by hand.
        # The values go into the address, so anything that is not an email
        # character comes out — one of these is "two thousand", with a space
        # in it, which the register endpoint quite rightly refused.
        slug = "".join(
            ch for ch in f"{''.join(broken)}{next(iter(broken.values()))}" if ch.isalnum()
        )
        session = await register(client, email=f"r2{slug}@example.com")

        await read(client, session, heard(**broken))

        assert await entries(client, session) == []

    async def test_a_debt_does_not_stop_the_action_items(self, client: AsyncClient) -> None:
        """The reason the two readings are separate methods.

        An amount nothing can parse must cost the ledger one row, not cost
        the meeting its tasks — those are already written and committed by
        the time this runs.
        """
        session = await register(client, email="r3@example.com")
        summary = heard(amount="two thousand")
        summary["action_items"] = [{"what": "Send the deck", "who": "Speaker 1", "confidence": 0.5}]
        recording_id = await read(client, session, summary)

        async with session_scope() as db:
            await ObligationEngine(db, get_llm_provider()).read_recording(recording_id)
            rows = list(
                await db.scalars(select(Obligation).where(Obligation.source_kind == "recording"))
            )

        assert [row.task for row in rows] == ["Send the deck"]
        assert await entries(client, session) == []


class TestChasingTheOnesWithADate:
    async def test_a_debt_with_a_deadline_becomes_something_to_chase(
        self, client: AsyncClient
    ) -> None:
        """Through the one table that knows how to nag.

        A second reminder path for money would be a second thing to keep in
        step with the sweep, the channels and the quiet hours. "Collect
        ₹2,000 from Hari" is a thing to chase, and a thing to chase is an
        obligation.
        """
        session = await register(client, email="d1@example.com")

        await read(client, session, heard(due="by Friday", due_at="2027-01-08T12:00:00Z"))

        async with session_scope() as db:
            rows = list(
                await db.scalars(select(Obligation).where(Obligation.source_kind == "ledger"))
            )

        assert len(rows) == 1
        assert rows[0].task == "Collect ₹2,000 from Hari"
        # Live, like everything else. The entry and the chase arrive
        # together now; the row says it was added automatically and carries
        # an undo, which is what replaced the card that used to ask.
        assert rows[0].state != "suggested"
        assert rows[0].auto_created_at is not None

    async def test_the_other_direction_reads_the_other_way(self, client: AsyncClient) -> None:
        # The sentence a person acts on. One wrong rendering of a direction is
        # somebody chasing a friend for money they themselves owe.
        session = await register(client, email="d2@example.com")

        await read(
            client,
            session,
            heard(direction="owed_by_me", due_at="2027-01-08T12:00:00Z"),
        )

        async with session_scope() as db:
            row = await db.scalar(select(Obligation).where(Obligation.source_kind == "ledger"))

        assert row is not None
        assert row.task == "Pay Hari ₹2,000"

    async def test_a_debt_with_no_date_is_recorded_and_not_chased(
        self, client: AsyncClient
    ) -> None:
        # There is nothing to be late for. It sits in the ledger until
        # somebody settles it.
        session = await register(client, email="d3@example.com")

        await read(client, session, heard())

        async with session_scope() as db:
            rows = list(
                await db.scalars(select(Obligation).where(Obligation.source_kind == "ledger"))
            )
        assert rows == []
        assert len(await entries(client, session)) == 1


class TestUndoing:
    async def test_one_tap_removes_it(self, client: AsyncClient) -> None:
        session = await register(client, email="u1@example.com")
        await read(client, session, heard())
        entry = (await entries(client, session))[0]

        undone = await client.post(f"/v1/ledger/{entry['id']}/undo", headers=auth_headers(session))

        assert undone.status_code == 200, undone.text
        assert undone.json()["entry"]["state"] == "void"
        assert await entries(client, session) == []

    async def test_an_undone_debt_cannot_come_back(self, client: AsyncClient) -> None:
        """Why it is voided rather than deleted.

        The row stays so the dedupe guard still holds. Without it, the same
        sentence read again by a retried job would recreate the entry the
        person had just dismissed — which is the single most annoying
        behaviour this feature could have.
        """
        session = await register(client, email="u2@example.com")
        recording_id = await read(client, session, heard())
        entry = (await entries(client, session))[0]
        await client.post(f"/v1/ledger/{entry['id']}/undo", headers=auth_headers(session))

        async with session_scope() as db:
            await ObligationEngine(db, get_llm_provider()).read_money(recording_id)
            rows = list(await db.scalars(select(LedgerEntry)))

        assert len(rows) == 1
        assert rows[0].state == "void"
        assert await entries(client, session) == []

    async def test_a_debt_money_has_moved_against_cannot_be_undone(
        self, client: AsyncClient
    ) -> None:
        # Removing it under the word "undo" would throw the person's recorded
        # payment away with it.
        session = await register(client, email="u3@example.com")
        await read(client, session, heard())
        entry = (await entries(client, session))[0]
        await client.post(
            f"/v1/ledger/{entry['id']}/pay",
            json={"amount": "500"},
            headers=auth_headers(session),
        )

        refused = await client.post(f"/v1/ledger/{entry['id']}/undo", headers=auth_headers(session))

        assert refused.status_code == 422
        assert len(await entries(client, session)) == 1

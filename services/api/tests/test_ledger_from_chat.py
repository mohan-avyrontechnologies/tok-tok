"""Money said in a chat message, as a ledger entry.

Reported as a bug after the Ledger shipped: "I will give you 2000 rupees on
Friday" from Hari created nothing. Only recordings fed the ledger, and the
reason was structural rather than an oversight in one branch — `read_message`
returned early whenever the message was not commitment-shaped, so a sentence
that settled a debt and promised no work never reached anything.

The test that matters most here is the direction flip. The extraction can
only report a direction from the sender's side — "I will give you 2000" is
*owed_by_me* for Hari — and the entry lives in the recipient's ledger, where
the same fact is *owed_to_me*. One flip, one place, and getting it backwards
asks somebody for money they are owed.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import auth_headers, open_direct, register, send
from tests.fake_llm import FakeLlmBase
from toktok.db.models import LedgerEntry
from toktok.db.session import session_scope
from toktok.modules.obligations.engine import ObligationEngine
from toktok.providers.interfaces import StructuredResult

pytestmark = pytest.mark.integration


def says(**money: Any) -> dict[str, Any]:
    """An extraction that reports a debt and no task."""
    return {
        "kind": "none",
        "confidence": 0.2,
        "task": "",
        "evidence_quote": "I will give you 2000 rupees on Friday",
        "money": {
            "direction": "owed_by_me",
            "amount": "2000",
            "currency": "INR",
            "confidence": 0.97,
            **money,
        },
    }


class FixedLlm(FakeLlmBase):
    """One extraction answer, whatever it is asked."""

    name = "fixed"

    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data

    async def extract(self, **_: Any) -> StructuredResult:
        return StructuredResult(data=self.data, model="fixed", input_tokens=1, output_tokens=1)

    async def read_audio(self, *args: Any, **kwargs: Any) -> str:
        raise AssertionError("not used")

    async def embed(self, *args: Any, **kwargs: Any) -> list[list[float]]:
        raise AssertionError("not used")

    async def read_file(self, *args: Any, **kwargs: Any) -> str:
        raise AssertionError("not used")


async def a_chat(client: AsyncClient) -> tuple[dict[str, Any], dict[str, Any], str]:
    """Hari and Dinesh, with assist on — which money extraction needs."""
    dinesh = await register(client, email="dinesh@example.com", display_name="Dinesh")
    hari = await register(client, email="hari@example.com", display_name="Hari")
    conversation = await open_direct(client, hari, dinesh["user"]["id"])
    enabled = await client.put(
        f"/v1/conversations/{conversation['id']}/assist",
        json={"enabled": True},
        headers=auth_headers(hari),
    )
    assert enabled.status_code == 200, enabled.text
    return hari, dinesh, conversation["id"]


async def said(
    client: AsyncClient, session: dict[str, Any], conversation_id: str, body: str
) -> str:
    """One message, and its id. `send` returns the response, not the body."""
    response = await send(client, session, conversation_id, body)
    assert response.status_code == 201, response.text
    message_id: str = response.json()["id"]
    return message_id


async def read(message_id: str, data: dict[str, Any]) -> None:
    async with session_scope() as db:
        await ObligationEngine(db, FixedLlm(data)).read_message(message_id)


async def ledger_of(client: AsyncClient, session: dict[str, Any]) -> list[dict[str, Any]]:
    response = await client.get("/v1/ledger", headers=auth_headers(session))
    assert response.status_code == 200, response.text
    return response.json()["entries"]  # type: ignore[no-any-return]


class TestADebtSaidInAMessage:
    async def test_it_lands_in_the_recipients_ledger_the_right_way_round(
        self, client: AsyncClient
    ) -> None:
        """The reported bug, and the flip.

        Hari says he will give Dinesh 2000. The extraction reports that from
        Hari's side as `owed_by_me`. Dinesh's ledger has to say the opposite.
        """
        hari, dinesh, conversation_id = await a_chat(client)
        message = await said(client, hari, conversation_id, "I will give you 2000 rupees on Friday")

        await read(message, says())

        entries = await ledger_of(client, dinesh)
        assert len(entries) == 1
        assert entries[0]["direction"] == "owed_to_me"
        assert entries[0]["amount"] == "₹2,000"
        assert entries[0]["counterparty_name"] == "Hari"
        assert entries[0]["counterparty_id"] == hari["user"]["id"]

    async def test_the_other_direction_also_flips(self, client: AsyncClient) -> None:
        # "You still owe me 2000" from Hari is `owed_to_me` for Hari, and so
        # `owed_by_me` for Dinesh. Both directions tested, because a flip
        # written once can be right in one direction and wrong in the other.
        hari, dinesh, conversation_id = await a_chat(client)
        message = await said(client, hari, conversation_id, "You still owe me 2000 rupees")

        await read(message, says(direction="owed_to_me"))

        entries = await ledger_of(client, dinesh)
        assert entries[0]["direction"] == "owed_by_me"

    async def test_nothing_is_written_to_the_senders_own_ledger(self, client: AsyncClient) -> None:
        """One entry, not a mirrored pair.

        The sender said it; they do not need reminding, and a notification
        quoting their own sentence back at them is noise. It also halves the
        blast radius of a wrong reading in the domain where a wrong row costs
        the most.
        """
        hari, _dinesh, conversation_id = await a_chat(client)
        message = await said(client, hari, conversation_id, "I will give you 2000 rupees on Friday")

        await read(message, says())

        assert await ledger_of(client, hari) == []

    async def test_it_says_where_it_came_from_and_can_be_undone(self, client: AsyncClient) -> None:
        hari, dinesh, conversation_id = await a_chat(client)
        message = await said(client, hari, conversation_id, "I will give you 2000 rupees on Friday")

        await read(message, says())

        entry = (await ledger_of(client, dinesh))[0]
        assert entry["auto"] is True
        assert entry["undoable"] is True
        assert entry["source_kind"] == "message"
        # The quoted words. "Why does my ledger think this" is the first
        # question anybody asks about money.
        assert "2000" in (entry["evidence"] or "")

    async def test_a_debt_is_read_even_when_the_message_promises_nothing(
        self, client: AsyncClient
    ) -> None:
        """The structural half of the bug.

        `kind` is 'none' here and the function used to return immediately. A
        message can settle a debt and commit to no work; reading money behind
        the task verdict meant chat never reached the ledger at all.
        """
        hari, dinesh, conversation_id = await a_chat(client)
        message = await said(client, hari, conversation_id, "The 2000 I owe you, by Friday")

        await read(message, says())

        assert len(await ledger_of(client, dinesh)) == 1

    async def test_reading_the_same_message_twice_does_not_double_it(
        self, client: AsyncClient
    ) -> None:
        hari, dinesh, conversation_id = await a_chat(client)
        message = await said(client, hari, conversation_id, "I will give you 2000 rupees on Friday")

        await read(message, says())
        await read(message, says())

        assert len(await ledger_of(client, dinesh)) == 1


class TestWhatChatWillNotRecord:
    @pytest.mark.parametrize("confidence", [0.69, 0.4, 0.0])
    async def test_anything_that_might_not_be_money(
        self, client: AsyncClient, confidence: float
    ) -> None:
        """The bar moved, and it is answering a different question now.

        It used to be 0.95 — the bar for acting *without asking*, back when
        the alternative was proposing the row. Nothing is proposed any more,
        so what is left is whether the sentence was about money at all, and
        the schema tells the model to score low for a price being discussed,
        a joke, or a number that might not be money. See
        `schemas.MONEY_HEARD`.
        """
        hari, dinesh, conversation_id = await a_chat(client)
        message = await said(client, hari, conversation_id, "maybe 2000 rupees or so")

        await read(message, says(confidence=confidence))

        assert await ledger_of(client, dinesh) == []

    async def test_money_that_has_already_moved_is_not_a_new_debt(
        self, client: AsyncClient
    ) -> None:
        """ "Here is the 2000 I owe you" must not create a debt.

        It reports one being settled. Recording it as a new debt would be
        exactly backwards — the person would be chased for money they had
        just paid.
        """
        hari, dinesh, conversation_id = await a_chat(client)
        message = await said(client, hari, conversation_id, "Here is the 2000 I owe you")

        await read(message, says(settles=True))

        assert await ledger_of(client, dinesh) == []

    async def test_a_group_message_records_nothing(self, client: AsyncClient) -> None:
        """ "You" needs exactly one other person in the room.

        In a group there is no single recipient, and guessing one would put a
        debt against the wrong name — which is the failure this whole module
        is written to avoid.
        """
        hari = await register(client, email="g-hari@example.com", display_name="Hari")
        dinesh = await register(client, email="g-dinesh@example.com", display_name="Dinesh")
        mohan = await register(client, email="g-mohan@example.com", display_name="Mohan")
        group = await client.post(
            "/v1/groups",
            json={
                "title": "Trip",
                "member_ids": [dinesh["user"]["id"], mohan["user"]["id"]],
            },
            headers=auth_headers(hari),
        )
        assert group.status_code == 201, group.text
        conversation_id = group.json()["id"]
        await client.put(
            f"/v1/conversations/{conversation_id}/assist",
            json={"enabled": True},
            headers=auth_headers(hari),
        )
        message = await said(client, hari, conversation_id, "I will give you 2000 rupees on Friday")

        await read(message, says())

        async with session_scope() as db:
            rows = list(await db.scalars(select(LedgerEntry)))
        assert rows == []

    @pytest.mark.parametrize(
        "broken",
        [
            {"amount": "two thousand"},
            {"amount": "-2000"},
            {"direction": "unclear"},
            {"currency": "KWD"},
        ],
    )
    async def test_anything_unreadable_is_dropped(
        self, client: AsyncClient, broken: dict[str, Any]
    ) -> None:
        hari, dinesh, conversation_id = await a_chat(client)
        message = await said(client, hari, conversation_id, "about 2000 rupees")

        await read(message, says(**broken))

        assert await ledger_of(client, dinesh) == []

    async def test_a_message_with_no_money_in_it_records_nothing(self, client: AsyncClient) -> None:
        hari, dinesh, conversation_id = await a_chat(client)
        message = await said(client, hari, conversation_id, "I will send the deck on Friday")

        await read(
            message,
            {
                "kind": "promise",
                "confidence": 0.9,
                "task": "Send the deck",
                "evidence_quote": "I will send the deck on Friday",
                "money": None,
            },
        )

        assert await ledger_of(client, dinesh) == []

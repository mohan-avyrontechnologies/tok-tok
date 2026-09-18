"""Voice routing, end to end.

The brief's example is the first test: say "send this to Abhilash and Uday"
and two messages arrive, one each. Everything after that is the ways it must
refuse.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, register

pytestmark = pytest.mark.integration

PASSWORD = "a-fine-passphrase-here"


async def person(client: AsyncClient, name: str) -> dict[str, Any]:
    return await register(
        client, email=f"{name.lower()}@example.com", display_name=name, password=PASSWORD
    )


async def address_book(
    client: AsyncClient, speaker: dict[str, Any], *names: str
) -> dict[str, dict[str, Any]]:
    """Register people and add them to the speaker's contacts.

    Contacts are the candidate set: the resolver must never be able to route
    to a stranger, however well the name matches.
    """
    people: dict[str, dict[str, Any]] = {}
    for name in names:
        account = await person(client, name)
        people[name] = account
        response = await client.post(
            "/v1/contacts",
            json={"email": f"{name.lower()}@example.com"},
            headers=auth_headers(speaker),
        )
        assert response.status_code == 201, response.text
    return people


async def route(client: AsyncClient, speaker: dict[str, Any], transcript: str) -> dict[str, Any]:
    response = await client.post(
        "/v1/ai/route", json={"transcript": transcript}, headers=auth_headers(speaker)
    )
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


class TestTheBriefsExample:
    async def test_send_this_to_abhilash_and_uday(self, client: AsyncClient) -> None:
        """Two names, two messages, one each."""
        speaker = await person(client, "Speaker")
        people = await address_book(client, speaker, "Abhilash", "Uday", "Priya")

        routing = await route(
            client,
            speaker,
            "Hey, today you need to complete the login logic. Send this to Abhilash and Uday.",
        )

        assert routing["intent"] == "send_message"
        assert routing["message_body"] == ("Hey, today you need to complete the login logic")
        assert [t["spoken"] for t in routing["targets"]] == ["Abhilash", "Uday"]
        assert all(t["decision"] == "confident" for t in routing["targets"])
        assert routing["requires_confirmation"] is False

        sent = await client.post(
            f"/v1/ai/routings/{routing['id']}/send", headers=auth_headers(speaker)
        )
        delivery = sent.json()

        assert sent.status_code == 200, sent.text
        assert len(delivery["message_ids"]) == 2
        assert delivery["auto_sent"] is True
        assert delivery["undo_seconds"] > 0

        # Each of them has it, and Priya does not.
        for name, expected in (("Abhilash", 1), ("Uday", 1), ("Priya", 0)):
            listing = await client.get("/v1/conversations", headers=auth_headers(people[name]))
            received = sum(
                1
                for c in listing.json()["conversations"]
                if c["last_message"] and "login logic" in (c["last_message"]["body"] or "")
            )
            assert received == expected, f"{name} should have {expected}"

    async def test_send_this_to_the_developers(self, client: AsyncClient) -> None:
        """A group is recognised — and still asks, because of the blast radius."""
        speaker = await person(client, "Speaker")
        people = await address_book(client, speaker, "Abhilash", "Uday")
        group = await client.post(
            "/v1/groups",
            json={
                "title": "Developers",
                "member_ids": [people[n]["user"]["id"] for n in ("Abhilash", "Uday")],
            },
            headers=auth_headers(speaker),
        )

        routing = await route(client, speaker, "Deploy is done. Send this to the developers.")
        target = routing["targets"][0]

        assert target["decision"] == "ambiguous"
        assert "groups are always confirmed" in target["reason"]
        assert target["candidates"][0]["target_id"] == group.json()["id"]
        assert target["candidates"][0]["target_type"] == "group"
        assert routing["requires_confirmation"] is True


class TestRefusing:
    async def test_a_name_nobody_answers_to_is_unresolved(self, client: AsyncClient) -> None:
        speaker = await person(client, "Speaker")
        await address_book(client, speaker, "Abhilash")

        routing = await route(client, speaker, "Standup at ten. Send this to Bartholomew.")
        assert routing["targets"][0]["decision"] == "unresolved"
        assert routing["requires_confirmation"] is True

    async def test_two_people_with_one_name_asks(self, client: AsyncClient) -> None:
        """The dangerous case: certain about the name, uncertain about the
        person."""
        speaker = await person(client, "Speaker")
        for email, name in (("priya@example.com", "Priya"), ("priyab@example.com", "Priya")):
            await register(client, email=email, display_name=name, password=PASSWORD)
            await client.post("/v1/contacts", json={"email": email}, headers=auth_headers(speaker))

        routing = await route(client, speaker, "Ready for review. Send this to Priya.")
        target = routing["targets"][0]

        assert target["decision"] == "ambiguous"
        assert len(target["candidates"]) >= 2
        assert routing["requires_confirmation"] is True

    async def test_a_note_with_no_instruction_is_not_routed(self, client: AsyncClient) -> None:
        speaker = await person(client, "Speaker")
        await address_book(client, speaker, "Abhilash")

        routing = await route(client, speaker, "Just thinking out loud about the schema.")
        assert routing["intent"] == "unknown"
        assert routing["targets"] == []
        assert routing["requires_confirmation"] is True

    async def test_partial_certainty_is_not_certainty(self, client: AsyncClient) -> None:
        """One name recognised and one not must not send half the message.

        Delivering to the person we recognised and silently dropping the other
        is its own failure — the speaker believes both received it.
        """
        speaker = await person(client, "Speaker")
        await address_book(client, speaker, "Abhilash")

        routing = await route(
            client, speaker, "Standup at ten. Send this to Abhilash and Bartholomew."
        )
        assert routing["requires_confirmation"] is True

        sent = await client.post(
            f"/v1/ai/routings/{routing['id']}/send", headers=auth_headers(speaker)
        )
        assert sent.status_code == 422

    async def test_a_stranger_is_not_a_candidate(self, client: AsyncClient) -> None:
        """Someone with an account but not in the speaker's contacts must be
        unreachable, however exactly the name matches."""
        speaker = await person(client, "Speaker")
        await person(client, "Abhilash")  # registered, deliberately not a contact

        routing = await route(client, speaker, "Hello. Send this to Abhilash.")
        assert routing["targets"][0]["decision"] == "unresolved"


class TestConfirming:
    async def test_choosing_a_recipient_sends_it(self, client: AsyncClient) -> None:
        speaker = await person(client, "Speaker")
        people = await address_book(client, speaker, "Abhilash", "Uday")

        routing = await route(client, speaker, "Ship it. Send this to the developers.")
        # Nothing resolved, so the user picks.
        confirmed = await client.post(
            f"/v1/ai/routings/{routing['id']}/confirm",
            json={"target_ids": [people["Uday"]["user"]["id"]]},
            headers=auth_headers(speaker),
        )
        delivery = confirmed.json()

        assert confirmed.status_code == 200, confirmed.text
        assert delivery["auto_sent"] is False
        assert delivery["undo_seconds"] == 0, "a deliberate send needs no undo"
        assert len(delivery["message_ids"]) == 1

    async def test_the_words_can_be_corrected_before_sending(self, client: AsyncClient) -> None:
        """A transcript is a guess at what was said. The speaker gets the
        last word."""
        speaker = await person(client, "Speaker")
        people = await address_book(client, speaker, "Abhilash")

        routing = await route(client, speaker, "Ship it. Send this to Abhilash.")
        await client.post(
            f"/v1/ai/routings/{routing['id']}/confirm",
            json={
                "target_ids": [people["Abhilash"]["user"]["id"]],
                "message_body": "Ship it after the review",
            },
            headers=auth_headers(speaker),
        )

        listing = await client.get("/v1/conversations", headers=auth_headers(people["Abhilash"]))
        assert listing.json()["conversations"][0]["last_message"]["body"] == (
            "Ship it after the review"
        )

    async def test_cannot_confirm_a_recipient_outside_the_address_book(
        self, client: AsyncClient
    ) -> None:
        """The chosen ids are re-checked, not trusted. Otherwise a client
        could confirm its way to anyone on the platform."""
        speaker = await person(client, "Speaker")
        await address_book(client, speaker, "Abhilash")
        stranger = await person(client, "Stranger")

        routing = await route(client, speaker, "Hello. Send this to Abhilash.")
        response = await client.post(
            f"/v1/ai/routings/{routing['id']}/confirm",
            json={"target_ids": [stranger["user"]["id"]]},
            headers=auth_headers(speaker),
        )
        assert response.status_code == 403

    async def test_someone_elses_routing_is_invisible(self, client: AsyncClient) -> None:
        speaker = await person(client, "Speaker")
        await address_book(client, speaker, "Abhilash")
        intruder = await person(client, "Intruder")

        routing = await route(client, speaker, "Secret. Send this to Abhilash.")
        response = await client.post(
            f"/v1/ai/routings/{routing['id']}/cancel", headers=auth_headers(intruder)
        )
        assert response.status_code == 404

    async def test_a_cancelled_routing_cannot_be_sent(self, client: AsyncClient) -> None:
        speaker = await person(client, "Speaker")
        await address_book(client, speaker, "Abhilash")

        routing = await route(client, speaker, "Never mind. Send this to Abhilash.")
        await client.post(f"/v1/ai/routings/{routing['id']}/cancel", headers=auth_headers(speaker))
        response = await client.post(
            f"/v1/ai/routings/{routing['id']}/send", headers=auth_headers(speaker)
        )
        assert response.status_code == 422


class TestUndo:
    async def test_an_auto_sent_message_can_be_taken_back(self, client: AsyncClient) -> None:
        speaker = await person(client, "Speaker")
        people = await address_book(client, speaker, "Abhilash")

        routing = await route(client, speaker, "Wrong message. Send this to Abhilash.")
        await client.post(f"/v1/ai/routings/{routing['id']}/send", headers=auth_headers(speaker))

        undone = await client.post(
            f"/v1/ai/routings/{routing['id']}/undo", headers=auth_headers(speaker)
        )
        assert undone.status_code == 204

        listing = await client.get("/v1/conversations", headers=auth_headers(people["Abhilash"]))
        last = listing.json()["conversations"][0]["last_message"]
        assert last["deleted_at"] is not None
        assert last["body"] is None

    async def test_a_confirmed_message_is_not_undoable(self, client: AsyncClient) -> None:
        """Something the user chose is theirs. Deleting it is the ordinary
        delete, not a special apology from the feature."""
        speaker = await person(client, "Speaker")
        people = await address_book(client, speaker, "Abhilash")

        routing = await route(client, speaker, "Hello. Send this to the developers.")
        await client.post(
            f"/v1/ai/routings/{routing['id']}/confirm",
            json={"target_ids": [people["Abhilash"]["user"]["id"]]},
            headers=auth_headers(speaker),
        )

        response = await client.post(
            f"/v1/ai/routings/{routing['id']}/undo", headers=auth_headers(speaker)
        )
        assert response.status_code == 422
        assert "sent deliberately" in response.json()["message"]


class TestAuditTrail:
    async def test_every_delivery_is_recorded_with_its_evidence(self, client: AsyncClient) -> None:
        """What makes routing accuracy measurable in production rather than
        anecdotal — and what answers "why did it go there" afterwards."""
        from sqlalchemy import select

        from toktok.db.models import AuditLog
        from toktok.db.session import session_scope

        speaker = await person(client, "Speaker")
        await address_book(client, speaker, "Abhilash", "Uday")

        routing = await route(client, speaker, "Standup at ten. Send this to Abhilash.")
        await client.post(f"/v1/ai/routings/{routing['id']}/send", headers=auth_headers(speaker))

        async with session_scope() as db:
            entry = await db.scalar(
                select(AuditLog).where(
                    AuditLog.action == "ai_router.delivered",
                    AuditLog.target_id == routing["id"],
                )
            )

        assert entry is not None, "the delivery was not recorded"
        assert entry.meta["transcript"] == "Standup at ten. Send this to Abhilash."
        assert entry.meta["auto_sent"] is True
        assert len(entry.meta["message_ids"]) == 1

        # The losing candidates are kept too: without them a misroute can only
        # be guessed at after the fact.
        ranked = entry.meta["evidence"]["resolutions"][0]["ranked"]
        assert ranked, "no candidate evidence was stored"
        assert "signals" in ranked[0]
        assert {"exact", "phonetic", "fuzzy", "prior"} <= set(ranked[0]["signals"])

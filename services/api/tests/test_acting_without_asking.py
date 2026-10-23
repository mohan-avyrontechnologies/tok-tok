"""Acting when confident, and undoing it in one tap.

Every action item from a recording used to arrive as a suggestion, however
plainly the transcript stated it — so "I'll send the deck by Friday" produced
a card asking whether the speaker had meant it, and four of those from one
meeting produced a form. The product's whole claim is that it keeps track so
nobody has to.

The other half is what makes that safe, and it is the half these test hardest:
a task that appeared on its own has to say so, and one tap has to take it
away. The failure being guarded against is not "the model was wrong" — it
will be — it is "the model was wrong and the person could not easily fix it".
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import auth_headers, open_direct, register
from tests.test_recordings import FakeLlm, a_recording, transcribe
from toktok.core.autonomy import ACT_WITHOUT_ASKING
from toktok.db.models import Obligation
from toktok.db.session import session_scope
from toktok.modules.obligations.engine import ObligationEngine
from toktok.providers.registry import get_llm_provider

pytestmark = pytest.mark.integration


def a_summary(**item: Any) -> dict[str, Any]:
    """A reading with one action item, overridden field by field."""
    return {
        "summary": "A short standup.",
        "key_points": [],
        "action_items": [
            {
                "what": "Send the deck",
                "who": "Speaker 1",
                "due": None,
                "for_me": True,
                "confidence": 0.95,
                **item,
            }
        ],
    }


async def read(
    client: AsyncClient, session: dict[str, Any], summary: dict[str, Any]
) -> list[Obligation]:
    recording = await a_recording(client, session)
    await transcribe(recording["id"], FakeLlm(summary=summary))
    async with session_scope() as db:
        await ObligationEngine(db, get_llm_provider()).read_recording(recording["id"])
    async with session_scope() as db:
        rows = await db.scalars(
            select(Obligation).where(
                Obligation.source_kind == "recording", Obligation.source_id == recording["id"]
            )
        )
        return list(rows)


async def views(client: AsyncClient, session: dict[str, Any]) -> dict[str, Any]:
    response = await client.get("/v1/obligations/views", headers=auth_headers(session))
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


class TestWhenItActs:
    async def test_a_plainly_stated_task_is_just_added(self, client: AsyncClient) -> None:
        session = await register(client, email="acts@example.com", display_name="Dinesh")

        rows = await read(client, session, a_summary())

        assert len(rows) == 1
        # Live, not `suggested`: it can remind, and nobody had to agree to it
        # first.
        assert rows[0].state == "accepted"
        assert rows[0].auto_created_at is not None

    async def test_it_lands_in_the_list_and_not_in_the_queue_to_confirm(
        self, client: AsyncClient
    ) -> None:
        # The visible difference, and the whole product change: four plainly
        # stated action items from one meeting are four things on a list
        # rather than four cards asking a question.
        session = await register(client, email="lands@example.com", display_name="Dinesh")
        await read(client, session, a_summary())

        body = await views(client, session)

        assert [item["title"] for item in body["mine"]] == ["Send the deck"]
        assert body["suggested"] == []

    async def test_the_row_says_it_was_added_automatically(self, client: AsyncClient) -> None:
        """A task nobody remembers creating has to say where it came from.

        This is most of what makes acting without asking acceptable. Without
        it the person is left comparing their memory against a list, which is
        a worse position than being asked in the first place.
        """
        session = await register(client, email="says@example.com", display_name="Dinesh")
        await read(client, session, a_summary())

        item = (await views(client, session))["mine"][0]

        assert item["auto"] is True
        assert item["undoable"] is True

    async def test_the_bar_is_the_one_the_module_states(self, client: AsyncClient) -> None:
        session = await register(client, email="bar@example.com", display_name="Dinesh")

        rows = await read(client, session, a_summary(confidence=ACT_WITHOUT_ASKING))

        assert rows[0].state == "accepted"


class TestWhenItAsks:
    async def test_an_unsure_reading_is_still_a_suggestion(self, client: AsyncClient) -> None:
        session = await register(client, email="unsure@example.com", display_name="Dinesh")

        rows = await read(client, session, a_summary(confidence=0.6))

        assert rows[0].state == "suggested"
        # And is not offered an undo: there is nothing to undo, and it
        # already has Confirm and Dismiss.
        assert rows[0].auto_created_at is None

    async def test_an_old_reading_with_no_confidence_is_a_suggestion(
        self, client: AsyncClient
    ) -> None:
        """The back-compatible direction.

        Every recording read before the field existed, and any model that
        omits it, behaves exactly as the product did last week. A missing
        confidence must never be read as a confident one.
        """
        session = await register(client, email="old@example.com", display_name="Dinesh")
        summary = a_summary()
        del summary["action_items"][0]["confidence"]

        rows = await read(client, session, summary)

        assert rows[0].state == "suggested"

    async def test_nothing_medical_is_added_without_asking(self, client: AsyncClient) -> None:
        # Medical ignores quiet hours by design, so a confident misreading is
        # a 3 AM alarm. Confidence is evidence about the words and not about
        # that.
        session = await register(client, email="med@example.com", display_name="Dinesh")

        rows = await read(client, session, a_summary(confidence=0.99, importance="medical"))

        assert rows[0].state == "suggested"
        assert rows[0].importance == "medical"

    async def test_a_task_naming_a_place_is_still_asked_about(self, client: AsyncClient) -> None:
        # Not a safety rule: a place-triggered task needs a saved place and an
        # edge to watch, and the extraction has neither. Added silently it
        # would be a task that never fires.
        session = await register(client, email="place@example.com", display_name="Dinesh")

        rows = await read(client, session, a_summary(confidence=0.99, where="home"))

        assert rows[0].state == "suggested"
        assert rows[0].place_text == "home"

    async def test_nothing_is_added_live_to_somebody_elses_list(self, client: AsyncClient) -> None:
        """A recording is not the other person's agreement.

        They were not asked and they did not press record. The person whose
        meeting it was sees a suggestion and decides — which is the rule the
        confirmation gate was built for, and the one thing this change does
        not move.
        """
        owner = await register(client, email="owner2@example.com", display_name="Dinesh")
        other = await register(client, email="hari2@example.com", display_name="Hari")
        await open_direct(client, owner, other["user"]["id"])

        rows = await read(client, owner, a_summary(who="Hari", for_me=False, confidence=0.99))

        assert rows[0].owner_id == other["user"]["id"]
        assert rows[0].state == "suggested"
        assert rows[0].auto_created_at is None


class TestUndoing:
    async def test_one_tap_takes_it_away(self, client: AsyncClient) -> None:
        session = await register(client, email="undo@example.com", display_name="Dinesh")
        rows = await read(client, session, a_summary())

        undone = await client.post(
            f"/v1/obligations/{rows[0].id}/undo", headers=auth_headers(session)
        )

        assert undone.status_code == 200, undone.text
        # `dismissed`, not `cancelled`. Those answer different questions —
        # work called off versus work never agreed to — and this keeps "what
        # did the assistant get wrong" a countable number.
        assert undone.json()["state"] == "dismissed"
        body = await views(client, session)
        assert body["mine"] == []
        assert body["today"] == []

    async def test_a_dismissed_suggestion_also_leaves_every_view(self, client: AsyncClient) -> None:
        """The same bug by the other door, and it predates all of this.

        `dismissed` is terminal, but the view bucketed by naming `completed`
        and `cancelled` explicitly rather than asking the machine — so a
        suggestion somebody threw away fell through into Mine and sat there
        as an outstanding commitment. Undo is what made it impossible to
        miss; the dismiss button has been doing it all along.
        """
        session = await register(client, email="ghost@example.com", display_name="Dinesh")
        rows = await read(client, session, a_summary(confidence=0.5))
        gone = await client.post(
            f"/v1/obligations/{rows[0].id}/dismiss", headers=auth_headers(session)
        )
        assert gone.status_code == 200, gone.text

        body = await views(client, session)

        assert body["suggested"] == []
        assert body["mine"] == []
        assert body["today"] == []
        assert body["done"] == []

    async def test_it_is_not_counted_as_finished(self, client: AsyncClient) -> None:
        # The reason `dismissed` exists at all: somebody's list of what they
        # got done must not quietly include the things a model got wrong.
        session = await register(client, email="notdone@example.com", display_name="Dinesh")
        rows = await read(client, session, a_summary())
        await client.post(f"/v1/obligations/{rows[0].id}/undo", headers=auth_headers(session))

        assert (await views(client, session))["done"] == []

    async def test_a_task_somebody_made_themselves_cannot_be_undone(
        self, client: AsyncClient
    ) -> None:
        """ "Undo" would be wrong about whose action was being reversed.

        A confirmed suggestion is a decision the person made. The verb for
        reversing that is cancel, and it already exists.
        """
        session = await register(client, email="mine2@example.com", display_name="Dinesh")
        rows = await read(client, session, a_summary(confidence=0.5))
        confirmed = await client.post(
            f"/v1/obligations/{rows[0].id}/confirm", headers=auth_headers(session)
        )
        assert confirmed.status_code == 200, confirmed.text

        refused = await client.post(
            f"/v1/obligations/{rows[0].id}/undo", headers=auth_headers(session)
        )

        assert refused.status_code == 422
        assert "cancel" in refused.text

    async def test_a_task_that_has_already_reminded_somebody_cannot(
        self, client: AsyncClient
    ) -> None:
        """Where "undo" stops being the honest word.

        A task that has interrupted somebody is a task they have seen. The
        button is gone from the row by then, and the endpoint says the same
        thing — a client one version behind must not be able to undo a task
        from last week.
        """
        session = await register(client, email="reminded@example.com", display_name="Dinesh")
        rows = await read(client, session, a_summary())

        async with session_scope() as db:
            row = await db.get(Obligation, rows[0].id)
            assert row is not None
            row.reminder_count = 1

        refused = await client.post(
            f"/v1/obligations/{rows[0].id}/undo", headers=auth_headers(session)
        )

        assert refused.status_code == 422
        assert (await views(client, session))["mine"] != []

    async def test_undoing_twice_is_refused(self, client: AsyncClient) -> None:
        session = await register(client, email="twice@example.com", display_name="Dinesh")
        rows = await read(client, session, a_summary())
        first = await client.post(
            f"/v1/obligations/{rows[0].id}/undo", headers=auth_headers(session)
        )
        assert first.status_code == 200

        again = await client.post(
            f"/v1/obligations/{rows[0].id}/undo", headers=auth_headers(session)
        )

        assert again.status_code == 422

    async def test_somebody_elses_task_does_not_exist(self, client: AsyncClient) -> None:
        owner = await register(client, email="o3@example.com", display_name="Dinesh")
        stranger = await register(client, email="s3@example.com", display_name="Nobody")
        rows = await read(client, owner, a_summary())

        refused = await client.post(
            f"/v1/obligations/{rows[0].id}/undo", headers=auth_headers(stranger)
        )

        # 404 rather than 403: confirming that an obligation with this id
        # exists is itself a leak, the rule this module already follows.
        assert refused.status_code == 404

    async def test_the_undo_is_in_the_event_log(self, client: AsyncClient) -> None:
        # "Why is this gone" has to be answerable, and by the person rather
        # than by the model: the actor is whoever tapped it.
        session = await register(client, email="log4@example.com", display_name="Dinesh")
        rows = await read(client, session, a_summary())
        await client.post(f"/v1/obligations/{rows[0].id}/undo", headers=auth_headers(session))

        detail = await client.get(f"/v1/obligations/{rows[0].id}", headers=auth_headers(session))
        events = detail.json()["events"]

        entry = next(event for event in events if event["event"] == "dismissed")
        assert entry["actor"] == "person"

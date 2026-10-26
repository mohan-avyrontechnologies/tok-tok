"""A task somebody set themselves, at a place they named.

Both reported from the same two recordings.

"I should meet a colleague on the way to office in Manikonda" produced a task
with no place attached, so the row had nothing to offer. "I need to meet the
colleague while I'm going to office, at Manikonda" produced no task at all —
only a line in the summary.

The causes were in the extraction contract rather than in the model:

`who` was a required field. That teaches the same lesson a required `due`
taught once before — that a commitment is a thing with a *named person* on
it — and a first-person intention has no name to give, so the item gets
dropped rather than invented. This file pins that it no longer is.

And `where` was described only with saved-place-shaped examples ("at home",
"at the chemist"), so a locality named in a sentence mostly about travelling
was not recognised as the place the task happens at.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import auth_headers, register
from tests.test_recordings import FakeLlm, a_recording, transcribe
from toktok.db.models import Obligation
from toktok.db.session import session_scope
from toktok.modules.obligations.engine import ObligationEngine
from toktok.modules.recordings.service import SUMMARY_SCHEMA
from toktok.providers.registry import get_llm_provider

pytestmark = pytest.mark.integration

#: What the recording actually said, and what a correct reading of it is.
AT_MANIKONDA: dict[str, Any] = {
    "summary": "A note about meeting a colleague.",
    "key_points": [],
    "action_items": [
        {
            "what": "Meet the colleague",
            # Null, which is the whole point: the speaker is talking about
            # themselves and there is no second person to name.
            "who": None,
            "for_me": True,
            "where": "Manikonda",
            "due": None,
            "confidence": 0.93,
        }
    ],
    "spoken_language": "en-IN",
}


class TestTheExtractionContract:
    def test_only_the_task_itself_is_required(self) -> None:
        """Three fields have been required here and two were mistakes.

        `due` required taught the model that a commitment has a time on it,
        and an eleven-second recording of somebody being asked to bring
        tiffin came back empty. `who` required taught it that a commitment
        has a named person on it, and "I need to meet the colleague at
        Manikonda" came back as a summary line.

        Asserted on the schema rather than through a model call, because the
        schema is the thing that was wrong and a stub cannot demonstrate a
        real model declining to answer.
        """
        required = SUMMARY_SCHEMA["properties"]["action_items"]["items"]["required"]

        assert required == ["what"]

    def test_the_instructions_name_the_first_person_case(self) -> None:
        # The prompt is the other half. A schema that permits a null `who`
        # and instructions that only describe one person asking another still
        # produces nothing for "I need to…".
        described = SUMMARY_SCHEMA["properties"]["action_items"]["description"]

        assert "themselves" in described
        for example in ("I need to", "I should"):
            assert example in described

    def test_a_named_locality_counts_as_a_place(self) -> None:
        """`where` described only places with a definite article.

        "at home", "at the chemist", "at the office" are all *described*
        places. A locality is a *named* one, and a sentence mostly about
        travelling to the office does not make Manikonda stop being where
        the meeting happens.
        """
        described = SUMMARY_SCHEMA["properties"]["action_items"]["items"]["properties"]["where"][
            "description"
        ]

        assert "Manikonda" in described
        # And the preposition rule, because "at Manikonda" is not a place
        # name and would not match a place confirmed as "Manikonda".
        assert "without the preposition" in described


class TestWhatReachesTheTask:
    async def test_a_first_person_intention_becomes_a_task(self, client: AsyncClient) -> None:
        session = await register(client, email="fp1@example.com", display_name="Dinesh")
        recording = await a_recording(client, session)
        await transcribe(recording["id"], FakeLlm(summary=AT_MANIKONDA))

        async with session_scope() as db:
            await ObligationEngine(db, get_llm_provider()).read_recording(recording["id"])
            rows = list(
                await db.scalars(select(Obligation).where(Obligation.source_id == recording["id"]))
            )

        assert [row.task for row in rows] == ["Meet the colleague"]
        # Theirs, from `for_me`, with nobody else named.
        assert rows[0].owner_id == session["user"]["id"]
        assert rows[0].assigner_id is None

    async def test_the_place_it_named_travels_with_it(self, client: AsyncClient) -> None:
        """Without this the row has nothing to offer.

        `place_text` is what the confirmation card asks about, so a task that
        lost it is a task that can never be tied to a fence — which is what
        was reported: a task in Mine with no way to make it fire anywhere.
        """
        session = await register(client, email="fp2@example.com", display_name="Dinesh")
        recording = await a_recording(client, session)
        await transcribe(recording["id"], FakeLlm(summary=AT_MANIKONDA))

        async with session_scope() as db:
            await ObligationEngine(db, get_llm_provider()).read_recording(recording["id"])
            row = await db.scalar(select(Obligation).where(Obligation.source_id == recording["id"]))

        assert row is not None
        assert row.place_text == "Manikonda"
        # And no place is chosen yet, which is the state the card exists for.
        assert row.place_id is None

    async def test_a_task_naming_a_place_is_created_with_the_words_it_named(
        self, client: AsyncClient
    ) -> None:
        """It used to arrive as a suggestion even at high confidence.

        The reason was real: a place-triggered task needs a place somebody
        has chosen, the extraction produces only the words, and a confident
        reading of the words does not choose a place. So it was asked about.

        Nothing is asked about now. `PlaceNaming.settle` picks the best
        local candidate — a locality over a business, nearer over further —
        and the row carries Change place for when it picks wrong. With no
        geocoder configured, as here, the task still arrives carrying the
        words, which is what the row shows and what the lookup works from.
        """
        session = await register(client, email="fp3@example.com", display_name="Dinesh")
        recording = await a_recording(client, session)
        await transcribe(recording["id"], FakeLlm(summary=AT_MANIKONDA))

        async with session_scope() as db:
            await ObligationEngine(db, get_llm_provider()).read_recording(recording["id"])
            row = await db.scalar(select(Obligation).where(Obligation.source_id == recording["id"]))

        assert row is not None
        assert row.state != "suggested"
        assert row.auto_created_at is not None
        assert row.place_text


class TestWhatTheRowCanSay:
    async def test_the_place_name_reaches_the_row(self, client: AsyncClient) -> None:
        """The second half of the reported bug.

        A client resolved the place's name against its own list of places,
        and that list excludes `mentioned` ones — so a task tied to
        Manikonda rendered with nowhere named. The server sends the label
        now, for every kind of place.
        """
        session = await register(client, email="fp4@example.com", display_name="Dinesh")
        recording = await a_recording(client, session)
        await transcribe(recording["id"], FakeLlm(summary=AT_MANIKONDA))
        async with session_scope() as db:
            await ObligationEngine(db, get_llm_provider()).read_recording(recording["id"])

        # Name the place, which is what the confirmation card does.
        found = await client.post(
            "/v1/places/resolve",
            json={"said": "Manikonda"},
            headers=auth_headers(session),
        )
        candidate = found.json()["candidates"][0]
        place = await client.post(
            "/v1/places/mentioned",
            json={
                "said": "Manikonda",
                "label": candidate["label"],
                "latitude": candidate["latitude"],
                "longitude": candidate["longitude"],
            },
            headers=auth_headers(session),
        )
        assert place.status_code == 201, place.text
        place_id = place.json()["id"]

        # Attach it, as the card does on the way to setting the trigger.
        async with session_scope() as db:
            row = await db.scalar(select(Obligation).where(Obligation.source_id == recording["id"]))
            assert row is not None
            row.place_id = place_id
            row.trigger = "arrive"
            row.state = "accepted"
            obligation_id = row.id

        views = await client.get("/v1/obligations/views", headers=auth_headers(session))
        rows = [
            item
            for bucket in views.json().values()
            if isinstance(bucket, list)
            for item in bucket
            if item["id"] == obligation_id
        ]

        assert rows, "the task is in no view at all"
        assert rows[0]["place_label"] == candidate["label"]
        # The words said are kept beside it: that is what a person
        # recognises, and the label is what tells two Manikondas apart.
        assert rows[0]["place_text"] == "Manikonda"

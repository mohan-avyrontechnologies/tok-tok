"""Which voice is me.

A transcript can tell two voices apart and cannot say whose they are. Every
decision downstream was therefore a guess: the extraction was handed the
reader's display name and asked whether each action item sounded like it was
theirs, and when it had no opinion the person holding the phone inherited the
task. The fixture in `test_recordings` has said `"who": "Speaker 2"` all
along — that is what the model actually returns, and until now it resolved to
nobody.

So the person says it themselves, once, and two things have to happen: the
transcript reads with names, and the tasks already found get re-decided. The
second half is the one worth testing hardest, because it is the one that can
corrupt something — an obligation somebody already accepted must not quietly
change hands.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import auth_headers, open_direct, register
from tests.test_recordings import FakeLlm, a_recording, transcribe
from toktok.db.models import Obligation, ObligationEvent
from toktok.db.session import session_scope
from toktok.modules.obligations.engine import ObligationEngine
from toktok.providers.registry import get_llm_provider

pytestmark = pytest.mark.integration

#: Two voices, and the second one takes both tasks on. The same shape
#: `test_recordings` uses, which is the shape the model really returns.
A_MEETING: dict[str, Any] = {
    "summary": "A short standup about the migration.",
    "key_points": ["The migration is blocked on an index"],
    "action_items": [
        {"what": "Finish the index", "who": "Speaker 2", "due": "Friday"},
        {"what": "Send the deck", "who": "Speaker 2", "due": None},
    ],
}


async def two_people(client: AsyncClient) -> tuple[dict[str, Any], dict[str, Any]]:
    """An owner and somebody they have a conversation with.

    The conversation is not decoration. A voice may only be mapped to
    somebody the owner already talks to — the same rule attribution uses —
    so without it the owner cannot name their colleague at all.
    """
    owner = await register(client, email="owner@example.com", display_name="Dinesh")
    other = await register(client, email="hari@example.com", display_name="Hari Prasad")
    await open_direct(client, owner, other["user"]["id"])
    return owner, other


async def a_read_meeting(
    client: AsyncClient, session: dict[str, Any], summary: dict[str, Any] | None = None
) -> str:
    """A ready recording whose action items have become obligations."""
    recording = await a_recording(client, session)
    await transcribe(recording["id"], FakeLlm(summary=summary or A_MEETING))
    async with session_scope() as db:
        await ObligationEngine(db, get_llm_provider()).read_recording(recording["id"])
    recording_id: str = recording["id"]
    return recording_id


async def rows_for(recording_id: str) -> list[Obligation]:
    async with session_scope() as db:
        found = await db.scalars(
            select(Obligation)
            .where(Obligation.source_kind == "recording", Obligation.source_id == recording_id)
            .order_by(Obligation.task)
        )
        return list(found)


async def set_speakers(
    client: AsyncClient, session: dict[str, Any], recording_id: str, speakers: dict[str, Any]
) -> Any:
    return await client.put(
        f"/v1/recordings/{recording_id}/speakers",
        json={"speakers": speakers},
        headers=auth_headers(session),
    )


class TestSayingWhoWasSpeaking:
    async def test_the_transcript_reads_with_names(self, client: AsyncClient) -> None:
        owner, _ = await two_people(client)
        recording_id = await a_read_meeting(client, owner)

        saved = await set_speakers(
            client,
            owner,
            recording_id,
            {"Speaker 1": {"user_id": owner["user"]["id"]}, "Speaker 2": {"name": "Hari"}},
        )
        assert saved.status_code == 200, saved.text
        speakers = saved.json()["recording"]["speakers"]

        # The name comes from the profile when the app sent an id alone: the
        # app has the id, and the display name is the server's to know.
        assert speakers["Speaker 1"]["name"] == "Dinesh"
        assert speakers["Speaker 1"]["is_me"] is True
        assert speakers["Speaker 2"]["name"] == "Hari"
        assert speakers["Speaker 2"]["is_me"] is False

    async def test_it_survives_a_fetch(self, client: AsyncClient) -> None:
        owner, _ = await two_people(client)
        recording_id = await a_read_meeting(client, owner)
        await set_speakers(client, owner, recording_id, {"Speaker 2": {"name": "Hari"}})

        detail = await client.get(f"/v1/recordings/{recording_id}", headers=auth_headers(owner))
        assert detail.json()["speakers"]["Speaker 2"]["name"] == "Hari"

    async def test_a_recording_nobody_has_identified_says_nothing(
        self, client: AsyncClient
    ) -> None:
        # Empty rather than a map of labels onto themselves. "Nobody has
        # said" and "the labels are right" are different claims, and the
        # screen shows different things for them.
        owner, _ = await two_people(client)
        recording_id = await a_read_meeting(client, owner)

        detail = await client.get(f"/v1/recordings/{recording_id}", headers=auth_headers(owner))
        assert detail.json()["speakers"] == {}

    async def test_clearing_a_voice_is_leaving_it_out(self, client: AsyncClient) -> None:
        # The map is sent whole, so an absent label is a cleared one. A
        # partial update would need a second convention for "I was wrong
        # about this one".
        owner, _ = await two_people(client)
        recording_id = await a_read_meeting(client, owner)
        await set_speakers(
            client,
            owner,
            recording_id,
            {"Speaker 1": {"name": "Dinesh"}, "Speaker 2": {"name": "Hari"}},
        )

        again = await set_speakers(client, owner, recording_id, {"Speaker 2": {"name": "Hari"}})
        assert set(again.json()["recording"]["speakers"]) == {"Speaker 2"}

    async def test_a_voice_that_never_spoke_is_refused(self, client: AsyncClient) -> None:
        """Rather than stored and silently never matched.

        The failure this prevents is not a person's mistake — nobody types
        these — it is a client sending a label the transcript does not use.
        Stored, it would be a feature that quietly does nothing; refused, it
        is a bug somebody can see.
        """
        owner, _ = await two_people(client)
        recording_id = await a_read_meeting(client, owner)

        refused = await set_speakers(client, owner, recording_id, {"Speaker 9": {"name": "Nobody"}})

        assert refused.status_code == 422
        assert "Speaker 9" in refused.text

    async def test_a_stranger_cannot_be_named(self, client: AsyncClient) -> None:
        """The same rule attribution follows, for the same reason.

        These ids become obligation owners. A map that accepted any id would
        be a way to put work on the list of somebody who was never in the
        conversation, from a recording they have never seen.
        """
        owner = await register(client, email="alone@example.com", display_name="Dinesh")
        stranger = await register(client, email="stranger@example.com", display_name="Nobody")
        recording_id = await a_read_meeting(client, owner)

        refused = await set_speakers(
            client, owner, recording_id, {"Speaker 2": {"user_id": stranger["user"]["id"]}}
        )

        assert refused.status_code == 422

    async def test_somebody_elses_recording_does_not_exist(self, client: AsyncClient) -> None:
        owner, other = await two_people(client)
        recording_id = await a_read_meeting(client, owner)

        refused = await set_speakers(client, other, recording_id, {"Speaker 2": {"name": "Hari"}})

        assert refused.status_code == 404


class TestWhatItDoesToTheTasks:
    async def test_the_tasks_of_an_identified_voice_change_hands(self, client: AsyncClient) -> None:
        """The whole point of the feature.

        `"who": "Speaker 2"` is what the extraction really returns, and it
        resolved to nobody: the name matcher scores a label at zero, so both
        tasks stayed with the person who made the recording. One tap, and
        they belong to the person who agreed to them.
        """
        owner, other = await two_people(client)
        recording_id = await a_read_meeting(client, owner)

        before = await rows_for(recording_id)
        assert [row.owner_id for row in before] == [owner["user"]["id"]] * 2

        response = await set_speakers(
            client, owner, recording_id, {"Speaker 2": {"user_id": other["user"]["id"]}}
        )

        assert response.status_code == 200, response.text
        body = response.json()
        assert {entry["task"] for entry in body["moved"]} == {"Finish the index", "Send the deck"}
        assert body["left_alone"] == 0

        after = await rows_for(recording_id)
        assert [row.owner_id for row in after] == [other["user"]["id"]] * 2
        # An assignment now, not a promise: somebody asked and somebody else
        # took it on, which is a different thing from a note to self.
        assert {row.kind for row in after} == {"assignment"}
        assert {row.assigner_id for row in after} == {owner["user"]["id"]}
        assert {tuple(row.waiting_ids) for row in after} == {(owner["user"]["id"],)}

    async def test_they_are_corrected_in_place(self, client: AsyncClient) -> None:
        """A correction, not a reassignment.

        `reassign` closes the original and opens a replacement — right for a
        person handing work over, wrong here. Nothing was agreed by anybody,
        so there is no transfer to record, and the row simply learns whose
        it was all along.

        Naming a speaker can move a task across the one line the product
        still draws, so the state has to follow the attribution. A task that
        was read as the recorder's own and turns out to be somebody else's
        must stop being live: it is on their list now and they have not seen
        it. Which is why this asserts `suggested` rather than merely "the
        same rows" — the alternative is a task that was agreed to by nobody,
        quietly chasing the person it just landed on.
        """
        owner, other = await two_people(client)
        recording_id = await a_read_meeting(client, owner)
        await set_speakers(
            client, owner, recording_id, {"Speaker 2": {"user_id": other["user"]["id"]}}
        )

        after = await rows_for(recording_id)
        moved = [row for row in after if row.assigner_id is not None]
        assert moved, "the correction moved nothing"
        assert all(row.state == "suggested" for row in moved)
        assert all(row.next_reminder_at is None for row in moved)
        assert all(row.auto_created_at is not None for row in after)
        # Two rows, not four. Re-running the reader would have made a second
        # pair under the new owner, because its dedupe key includes the owner.
        assert len(after) == 2

    async def test_identifying_my_own_voice_keeps_the_task(self, client: AsyncClient) -> None:
        # And the map beats the extraction's guess in both directions: this
        # one has `for_me` absent, so before the map these were nobody's and
        # defaulted to the owner for the wrong reason.
        owner, _ = await two_people(client)
        recording_id = await a_read_meeting(client, owner)

        response = await set_speakers(
            client, owner, recording_id, {"Speaker 2": {"user_id": owner["user"]["id"]}}
        )

        assert response.json()["moved"] == []
        after = await rows_for(recording_id)
        assert [row.owner_id for row in after] == [owner["user"]["id"]] * 2
        assert {row.assigner_id for row in after} == {None}

    async def test_a_voice_with_no_account_leaves_the_task_with_me(
        self, client: AsyncClient
    ) -> None:
        """The landlord case.

        Plenty of people in a recording are not in the app, and a task cannot
        be owned by somebody who has no list. The owner keeps it — which is
        what happened before too, by accident. The difference is that it is
        now a known answer, so the screen can say whose words it was.
        """
        owner, _ = await two_people(client)
        recording_id = await a_read_meeting(client, owner)

        response = await set_speakers(
            client, owner, recording_id, {"Speaker 2": {"name": "the landlord"}}
        )

        assert response.json()["moved"] == []
        assert [row.owner_id for row in await rows_for(recording_id)] == [owner["user"]["id"]] * 2

    async def test_a_task_somebody_already_accepted_is_left_alone(
        self, client: AsyncClient
    ) -> None:
        """The decision this feature is not allowed to undo.

        Somebody looked at that task and dealt with it. Moving it on the
        strength of a speaker label edited afterwards would quietly reverse a
        person's decision, which is worse than a task with the wrong owner —
        and they can still reassign it themselves, which writes the transfer
        honestly in both histories.

        The engagement used to be confirming a suggestion. Tasks are born
        live now, so accepting one is not a move the machine has — what
        marks a row as dealt with is `can_undo` saying no, and finishing it
        is the plainest way to get there.
        """
        owner, other = await two_people(client)
        recording_id = await a_read_meeting(client, owner)

        rows = await rows_for(recording_id)
        accepted = next(row for row in rows if row.task == "Send the deck")
        answered = await client.post(
            f"/v1/obligations/{accepted.id}/complete", headers=auth_headers(owner)
        )
        assert answered.status_code == 200, answered.text

        response = await set_speakers(
            client, owner, recording_id, {"Speaker 2": {"user_id": other["user"]["id"]}}
        )

        body = response.json()
        # Said, not swallowed. A screen that silently does one of two things
        # is how this feature would stop being believed.
        assert [entry["task"] for entry in body["moved"]] == ["Finish the index"]
        assert body["left_alone"] == 1

        after = {row.task: row.owner_id for row in await rows_for(recording_id)}
        assert after["Finish the index"] == other["user"]["id"]
        assert after["Send the deck"] == owner["user"]["id"]

    async def test_the_change_of_hands_is_in_the_log(self, client: AsyncClient) -> None:
        # An obligation whose owner changed with nothing saying why is the
        # kind of thing nobody can account for afterwards.
        owner, other = await two_people(client)
        recording_id = await a_read_meeting(client, owner)
        await set_speakers(
            client, owner, recording_id, {"Speaker 2": {"user_id": other["user"]["id"]}}
        )

        moved = (await rows_for(recording_id))[0]
        async with session_scope() as db:
            events = list(
                await db.scalars(
                    select(ObligationEvent).where(ObligationEvent.obligation_id == moved.id)
                )
            )

        entry = next(event for event in events if event.event == "reattributed")
        # The state did not change; the attribution did. Recording it as a
        # transition between two different states would be a lie about what
        # happened.
        assert entry.from_state == entry.to_state
        assert entry.actor == "person"
        assert entry.actor_id == owner["user"]["id"]

    async def test_saying_it_again_changes_nothing(self, client: AsyncClient) -> None:
        # The sheet is a thing somebody can open twice. The second save must
        # not produce a second set of moves, or a second log entry on a row
        # that has not moved.
        owner, other = await two_people(client)
        recording_id = await a_read_meeting(client, owner)
        voices = {"Speaker 2": {"user_id": other["user"]["id"]}}
        await set_speakers(client, owner, recording_id, voices)

        again = await set_speakers(client, owner, recording_id, voices)

        assert again.json()["moved"] == []
        assert again.json()["left_alone"] == 0

    async def test_a_name_in_the_map_resolves_a_task_that_names_them(
        self, client: AsyncClient
    ) -> None:
        """Not just the labels.

        The extraction sometimes returns a real name, and the map is the
        better source for it: these are the people who were actually in the
        room, so a first name resolves here where the general matcher would
        have to consider everybody the owner has ever spoken to.
        """
        owner, other = await two_people(client)
        recording_id = await a_read_meeting(
            client,
            owner,
            {
                "summary": "A standup.",
                "key_points": [],
                "action_items": [{"what": "Send the deck", "who": "Hari", "due": None}],
            },
        )

        await set_speakers(
            client, owner, recording_id, {"Speaker 2": {"user_id": other["user"]["id"]}}
        )

        assert [row.owner_id for row in await rows_for(recording_id)] == [other["user"]["id"]]

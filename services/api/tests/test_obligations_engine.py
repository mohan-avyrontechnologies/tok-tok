"""Reading real messages and real recordings into obligations.

`test_obligations_core.py` proves the state machine. `test_obligations.py`
proves the service against the database. This proves the part that decides
*whether anything happens at all* — the gate, the name resolution, and the
sweep — which is where the damage would be done if it were wrong.

The model is stubbed throughout. What is under test is every decision the
model does not make: when it is asked, whose name resolves to whom, which open
item a reply is allowed to touch, and what the clock does on its own.

The test this file exists for is `TestOrdinaryChatIsLeftAlone`. A system that
reads every message for obligations and is occasionally wrong is worse than no
system, because the wrongness lands on somebody's phone.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, ClassVar

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import auth_headers, open_direct, register
from tests.fake_llm import FakeLlmBase
from toktok.config import get_settings
from toktok.db.models import Conversation, Obligation, Recording
from toktok.db.session import session_scope
from toktok.modules.obligations.engine import ObligationEngine
from toktok.modules.obligations.service import ObligationService
from toktok.providers.interfaces import StructuredResult

pytestmark = pytest.mark.integration

TOMORROW = dt.datetime.now(dt.UTC) + dt.timedelta(days=1)


class FakeLlm(FakeLlmBase):
    """Answers whatever the test told it to, and counts the asking.

    The count is half the point: the gate is supposed to stop most messages
    before they cost anything, and a test that only checked the rows would not
    notice the engine quietly extracting on every "ok thanks".
    """

    name = "fake"

    def __init__(self, *answers: dict[str, Any]) -> None:
        self.answers = list(answers)
        self.calls = 0
        self.prompts: list[str] = []

    async def extract(self, **kwargs: Any) -> StructuredResult:
        self.calls += 1
        self.prompts.append(str(kwargs.get("system", "")))
        answer = self.answers[min(self.calls - 1, len(self.answers) - 1)] if self.answers else {}
        return StructuredResult(data=answer, model="fake-1", input_tokens=10, output_tokens=5)

    async def embed(self, *args: Any, **kwargs: Any) -> list[list[float]]:
        raise AssertionError("the obligation engine must never embed")

    async def read_file(self, *args: Any, **kwargs: Any) -> str:
        raise AssertionError("the obligation engine must never read images")

    async def read_audio(self, *args: Any, **kwargs: Any) -> str:
        raise AssertionError("the obligation engine must never transcribe")


def an_assignment(*, task: str = "complete this task", confidence: float = 0.95) -> dict[str, Any]:
    return {
        "kind": "assignment",
        "confidence": confidence,
        "task": task,
        "assignee_name": None,
        "deadline_text": "tomorrow at 11 AM",
        "deadline_at": TOMORROW.isoformat(),
        "relates_to": None,
        "evidence_quote": "Please complete this task by tomorrow at 11:00 AM",
    }


NOTHING: dict[str, Any] = {
    "kind": "none",
    "confidence": 0.99,
    "task": "",
    "evidence_quote": "",
    "relates_to": None,
}


async def say(client: AsyncClient, session: dict[str, Any], conversation_id: str, body: str) -> str:
    response = await client.post(
        f"/v1/conversations/{conversation_id}/messages",
        json={"type": "text", "body": body},
        headers=auth_headers(session),
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def read(message_id: str, llm: FakeLlm) -> list[str]:
    """The worker's obligation pass, without the worker. Returns the states."""
    async with session_scope() as db:
        return [row.state for row in await ObligationEngine(db, llm).read_message(message_id)]


async def obligations_in(conversation_id: str) -> list[Obligation]:
    async with session_scope() as db:
        rows = await db.scalars(
            select(Obligation).where(Obligation.conversation_id == conversation_id)
        )
        return list(rows)


class TestOrdinaryChatIsLeftAlone:
    """Zero obligations, zero notifications, and mostly zero model calls.

    The safety requirement the whole feature is judged on. Everything below is
    a real sentence somebody sends in a day of chat.
    """

    ORDINARY: ClassVar[list[str]] = [
        "hey",
        "good morning",
        "thanks!",
        "haha yeah",
        "ok",
        "I am in a meeting right now",
        "sorry, can't talk",
        "did you see the match last night",
        "lunch?",
        "sounds good",
        "the weather is terrible today",
        "call me when you get a chance",
        "I sent it yesterday",
        "we could move the office to Pune if we wanted",
        "my train was late again",
    ]

    @pytest.mark.parametrize("body", ORDINARY)
    async def test_nothing_is_created(self, client: AsyncClient, body: str) -> None:
        a = await register(client, email=f"a-ord-{abs(hash(body))}@example.com", display_name="A")
        b = await register(client, email=f"b-ord-{abs(hash(body))}@example.com", display_name="B")
        conversation = await open_direct(client, a, b["user"]["id"])

        message_id = await say(client, a, conversation["id"], body)
        llm = FakeLlm(NOTHING)
        assert await read(message_id, llm) == []
        assert await obligations_in(conversation["id"]) == []

    async def test_most_of_it_never_reaches_the_model(self, client: AsyncClient) -> None:
        """The gate, measured.

        Not an optimisation. An extraction on every message in every chat is
        both the cost case and the risk case — every call is another chance to
        manufacture an obligation out of a greeting.
        """
        a = await register(client, email="a-gate@example.com", display_name="A")
        b = await register(client, email="b-gate@example.com", display_name="B")
        conversation = await open_direct(client, a, b["user"]["id"])

        llm = FakeLlm(NOTHING)
        for body in self.ORDINARY:
            await read(await say(client, a, conversation["id"], body), llm)

        # "call me when you get a chance" is commitment-shaped and is allowed
        # through to be judged; the rest are not. The exact number matters less
        # than it being a small minority.
        assert llm.calls <= 3, f"the gate let {llm.calls} of {len(self.ORDINARY)} through"


class TestTheGateOpensWhenItMust:
    async def test_a_bare_ok_is_read_when_something_is_open(self, client: AsyncClient) -> None:
        """The reason the gate is not regex alone.

        "Ok, will do" trips no pattern in any language — it is two ordinary
        words. It is also exactly the message that has to be understood as
        acceptance, so an open obligation is itself a reason to look.
        """
        a = await register(client, email="a-open@example.com", display_name="A")
        b = await register(client, email="b-open@example.com", display_name="B")
        conversation = await open_direct(client, a, b["user"]["id"])

        asked = await say(client, a, conversation["id"], "Please complete this task by 11")
        await read(asked, FakeLlm(an_assignment()))

        existing = await obligations_in(conversation["id"])
        assert len(existing) == 1
        assert existing[0].owner_id == b["user"]["id"]

        # Now B says two words. Without the open-items rule this is never read.
        replied = await say(client, b, conversation["id"], "ok")
        llm = FakeLlm(
            {
                "kind": "acceptance",
                "confidence": 0.9,
                "task": "complete this task",
                "relates_to": existing[0].id,
                "evidence_quote": "ok",
                "deadline_at": None,
            }
        )
        assert await read(replied, llm) == ["accepted"]
        assert llm.calls == 1

    async def test_the_open_items_are_handed_to_the_model(self, client: AsyncClient) -> None:
        """`relates_to` cannot work unless the model is told the ids."""
        a = await register(client, email="a-ctx@example.com", display_name="A")
        b = await register(client, email="b-ctx@example.com", display_name="B")
        conversation = await open_direct(client, a, b["user"]["id"])

        asked = await say(client, a, conversation["id"], "Please complete this task by 11")
        await read(asked, FakeLlm(an_assignment()))
        existing = (await obligations_in(conversation["id"]))[0]

        llm = FakeLlm(NOTHING)
        await read(await say(client, b, conversation["id"], "ok"), llm)
        assert existing.id in llm.prompts[0]
        assert "complete this task" in llm.prompts[0]


class TestTheModelIsNotTrusted:
    async def test_a_reading_with_no_quote_is_refused(self, client: AsyncClient) -> None:
        """A model that cannot point at the sentence did not find one."""
        a = await register(client, email="a-nq@example.com", display_name="A")
        b = await register(client, email="b-nq@example.com", display_name="B")
        conversation = await open_direct(client, a, b["user"]["id"])

        message_id = await say(client, a, conversation["id"], "Please complete this task by 11")
        unquoted = an_assignment() | {"evidence_quote": ""}
        assert await read(message_id, FakeLlm(unquoted)) == []
        assert await obligations_in(conversation["id"]) == []

    async def test_an_unsure_reading_is_refused(self, client: AsyncClient) -> None:
        a = await register(client, email="a-lc@example.com", display_name="A")
        b = await register(client, email="b-lc@example.com", display_name="B")
        conversation = await open_direct(client, a, b["user"]["id"])

        message_id = await say(client, a, conversation["id"], "Please complete this task by 11")
        # Assignment needs 0.85 — the strictest threshold, because this is the
        # kind that invents work for somebody who was never asked.
        assert await read(message_id, FakeLlm(an_assignment(confidence=0.7))) == []
        assert await obligations_in(conversation["id"]) == []

    async def test_an_id_from_nowhere_moves_nothing(self, client: AsyncClient) -> None:
        """`relates_to` has to name an item that was actually handed over.

        A model returning an id it was never given is hallucinating, and acting
        on it would move an obligation in a conversation this message is not
        even in.
        """
        a = await register(client, email="a-gh@example.com", display_name="A")
        b = await register(client, email="b-gh@example.com", display_name="B")
        conversation = await open_direct(client, a, b["user"]["id"])

        asked = await say(client, a, conversation["id"], "Please complete this task by 11")
        await read(asked, FakeLlm(an_assignment()))

        replied = await say(client, b, conversation["id"], "ok")
        invented = {
            "kind": "completion",
            "confidence": 0.9,
            "task": "x",
            "relates_to": "01JJJJJJJJJJJJJJJJJJJJJJJJ",
            "evidence_quote": "ok",
        }
        assert await read(replied, FakeLlm(invented)) == []
        # Untouched, in the state a task nobody has answered sits in.
        assert (await obligations_in(conversation["id"]))[0].state == "suggested"

    async def test_an_acceptance_of_nothing_creates_nothing(self, client: AsyncClient) -> None:
        """ "Yes, done" with nothing open is not a tracked task.

        Creating a completed obligation out of it would be recording work
        nobody was waiting on, which is clutter that looks like data.
        """
        a = await register(client, email="a-an@example.com", display_name="A")
        b = await register(client, email="b-an@example.com", display_name="B")
        conversation = await open_direct(client, a, b["user"]["id"])

        message_id = await say(client, a, conversation["id"], "done, finished it")
        reading = {
            "kind": "completion",
            "confidence": 0.9,
            "task": "the thing",
            "relates_to": None,
            "evidence_quote": "done, finished it",
        }
        assert await read(message_id, FakeLlm(reading)) == []
        assert await obligations_in(conversation["id"]) == []


class TestWhoWasAsked:
    async def test_a_direct_chat_needs_no_name(self, client: AsyncClient) -> None:
        """Structural: there is exactly one other person in the room."""
        a = await register(client, email="a-who1@example.com", display_name="A")
        b = await register(client, email="b-who1@example.com", display_name="B")
        conversation = await open_direct(client, a, b["user"]["id"])

        message_id = await say(client, a, conversation["id"], "Please complete this task by 11")
        await read(message_id, FakeLlm(an_assignment()))

        found = (await obligations_in(conversation["id"]))[0]
        assert found.owner_id == b["user"]["id"]
        assert found.assigner_id == a["user"]["id"]

    async def test_a_group_with_no_name_creates_nothing(self, client: AsyncClient) -> None:
        """A task assigned to the room is assigned to nobody.

        Guessing the most likely member is how somebody gets nagged about work
        that was never theirs — and in front of other people, which is the
        failure that loses a user.
        """
        a = await register(client, email="a-who2@example.com", display_name="A")
        b = await register(client, email="b-who2@example.com", display_name="B")
        c = await register(client, email="c-who2@example.com", display_name="C")
        group_id = await _a_group(client, a, [b["user"]["id"], c["user"]["id"]])

        message_id = await say(client, a, group_id, "Please complete this task by 11")
        assert await read(message_id, FakeLlm(an_assignment())) == []
        assert await obligations_in(group_id) == []

    async def test_a_named_person_in_a_group_is_resolved(self, client: AsyncClient) -> None:
        a = await register(client, email="a-who3@example.com", display_name="Anil")
        b = await register(client, email="b-who3@example.com", display_name="Bhavna Rao")
        c = await register(client, email="c-who3@example.com", display_name="Chandra")
        group_id = await _a_group(client, a, [b["user"]["id"], c["user"]["id"]])
        message_id = await say(client, a, group_id, "Bhavna, please complete this by 11")
        # A first name, which is how people are addressed in chat.
        reading = an_assignment() | {"assignee_name": "Bhavna"}
        # `suggested`, because Bhavna has not agreed to anything: Anil typed
        # it and a model read her name off it. See `TestSomebodyElsesList`
        # in `test_acting_without_asking.py`.
        assert await read(message_id, FakeLlm(reading)) == ["suggested"]

        found = (await obligations_in(group_id))[0]
        assert found.owner_id == b["user"]["id"]

    async def test_an_ambiguous_name_asks_which_one(self, client: AsyncClient) -> None:
        """Two people called Priya is an ordinary situation, and it now asks.

        The rule it must not break is still here: *neither* Priya gets the
        task. Picking the better-scoring one is a coin toss, and the cost of
        losing lands on whichever of them it was not.

        What changed is the other half. This used to create nothing at all,
        so a commitment somebody made out loud left no trace because two
        people share a first name — the product failing at its one job over a
        detail it could simply have asked about. The row now stays with the
        person who said it, labelled with the name it could not settle, and
        chases nobody until they pick.
        """
        a = await register(client, email="a-who4@example.com", display_name="Anil")
        b = await register(client, email="b-who4@example.com", display_name="Priya Singh")
        c = await register(client, email="c-who4@example.com", display_name="Priya Nair")
        group_id = await _a_group(client, a, [b["user"]["id"], c["user"]["id"]])
        message_id = await say(client, a, group_id, "Priya, please complete this by 11")
        reading = an_assignment() | {"assignee_name": "Priya"}

        assert await read(message_id, FakeLlm(reading)) == ["suggested"]

        rows = await obligations_in(group_id)
        assert len(rows) == 1
        row = rows[0]
        # Not either Priya. The assertion this test has always been for.
        assert row.owner_id not in {b["user"]["id"], c["user"]["id"]}
        assert row.owner_id == a["user"]["id"]
        # And the question, on the row.
        assert row.for_text == "Priya"
        # Nothing scheduled: a row that does not know whose it is cannot
        # chase anybody, and there is nobody to chase.
        assert row.next_reminder_at is None
        # No assigner either. `create` reads that field to decide whether a
        # row is waiting on somebody's consent, and a row still asking *who*
        # must not already be waiting on an answer from them.
        assert row.assigner_id is None

    async def test_picking_hands_it_over_and_is_remembered(self, client: AsyncClient) -> None:
        """The tap the whole feature exists for, and the two things it does.

        It hands the task to the right Priya — as something she accepts,
        because picking the wrong one is still possible and the cost of that
        has to stay one tap on "Not mine". And it remembers the answer, so
        the next "Priya" is not the same question again: a product that asks
        for ever has not learned anything, and by the tenth time the honest
        reading is that it is not listening.
        """
        a = await register(client, email="a-who5@example.com", display_name="Anil")
        b = await register(client, email="b-who5@example.com", display_name="Priya Singh")
        c = await register(client, email="c-who5@example.com", display_name="Priya Nair")
        group_id = await _a_group(client, a, [b["user"]["id"], c["user"]["id"]])
        message_id = await say(client, a, group_id, "Priya, please complete this by 11")
        await read(message_id, FakeLlm(an_assignment() | {"assignee_name": "Priya"}))
        asking = (await obligations_in(group_id))[0]

        offered = await client.get(f"/v1/obligations/{asking.id}/who", headers=auth_headers(a))
        assert offered.status_code == 200, offered.text
        body = offered.json()
        assert body["said"] == "Priya"
        # Both of them, labelled by the thing that tells them apart. The
        # display names are "Priya" twice, which is the whole problem.
        shown = {person["full_name"] for person in body["people"]}
        assert {"Priya Singh", "Priya Nair"} <= shown

        handed = await client.post(
            f"/v1/obligations/{asking.id}/who",
            json={"user_id": b["user"]["id"]},
            headers=auth_headers(a),
        )

        assert handed.status_code == 200, handed.text
        async with session_scope() as db:
            after = await db.get(Obligation, asking.id)
            assert after is not None
            assert after.owner_id == b["user"]["id"]
            assert after.assigner_id == a["user"]["id"]
            # Cleared, or the row would go on asking a question that has been
            # answered.
            assert after.for_text is None
            # Still hers to accept. Picking the wrong Priya is possible, so
            # the hand-over goes through the same gate as everything else.
            assert after.state == "suggested"

        # And asked once. The second "Priya" settles without a card.
        again = await say(client, a, group_id, "Priya, please also send the deck")
        states = await read(
            again, FakeLlm(an_assignment(task="send the deck") | {"assignee_name": "Priya"})
        )

        assert states == ["suggested"]
        settled = [row for row in await obligations_in(group_id) if row.task == "send the deck"]
        assert len(settled) == 1
        assert settled[0].owner_id == b["user"]["id"]
        assert settled[0].for_text is None

    async def test_nobody_else_may_answer_for_you(self, client: AsyncClient) -> None:
        """Only the person who said the sentence decides who it was about.

        A row waiting on "which Priya" sits with whoever was speaking, so
        anybody else answering would be deciding about a sentence they did
        not say — and the answer puts a task on somebody's list.
        """
        a = await register(client, email="a-who6@example.com", display_name="Anil")
        b = await register(client, email="b-who6@example.com", display_name="Priya Singh")
        c = await register(client, email="c-who6@example.com", display_name="Priya Nair")
        group_id = await _a_group(client, a, [b["user"]["id"], c["user"]["id"]])
        message_id = await say(client, a, group_id, "Priya, please complete this by 11")
        await read(message_id, FakeLlm(an_assignment() | {"assignee_name": "Priya"}))
        asking = (await obligations_in(group_id))[0]

        refused = await client.post(
            f"/v1/obligations/{asking.id}/who",
            json={"user_id": b["user"]["id"]},
            headers=auth_headers(b),
        )

        assert refused.status_code in (403, 404), refused.text

    async def test_a_stranger_cannot_be_named_as_the_answer(self, client: AsyncClient) -> None:
        """The shortlist is re-derived, not trusted from the request.

        Otherwise the one endpoint whose job is to put a task on somebody's
        list would accept any account id in the organisation — a worse hole
        than the guessing it replaced.
        """
        a = await register(client, email="a-who7@example.com", display_name="Anil")
        b = await register(client, email="b-who7@example.com", display_name="Priya Singh")
        c = await register(client, email="c-who7@example.com", display_name="Priya Nair")
        stranger = await register(client, email="x-who7@example.com", display_name="Mohan Rao")
        group_id = await _a_group(client, a, [b["user"]["id"], c["user"]["id"]])
        message_id = await say(client, a, group_id, "Priya, please complete this by 11")
        await read(message_id, FakeLlm(an_assignment() | {"assignee_name": "Priya"}))
        asking = (await obligations_in(group_id))[0]

        refused = await client.post(
            f"/v1/obligations/{asking.id}/who",
            json={"user_id": stranger["user"]["id"]},
            headers=auth_headers(a),
        )

        assert refused.status_code == 422, refused.text


class TestReadingTwice:
    async def test_a_retried_job_creates_one_obligation(self, client: AsyncClient) -> None:
        """Retries are ordinary. A queue replay must not double somebody's work."""
        a = await register(client, email="a-twice@example.com", display_name="A")
        b = await register(client, email="b-twice@example.com", display_name="B")
        conversation = await open_direct(client, a, b["user"]["id"])

        message_id = await say(client, a, conversation["id"], "Please complete this task by 11")
        llm = FakeLlm(an_assignment())
        first = await read(message_id, llm)
        second = await read(message_id, llm)

        assert first == ["suggested"]
        assert second == []  # refused by the uniqueness guard, not raised
        assert len(await obligations_in(conversation["id"])) == 1


class TestAMeetingBecomesObligations:
    """Requirement 8: recording action items feed the same engine."""

    async def test_three_people_get_three_independent_obligations(
        self, client: AsyncClient
    ) -> None:
        owner = await register(client, email="o-rec@example.com", display_name="Anil")
        people = {}
        for name, email in (("Bhavna", "b-rec"), ("Chandra", "c-rec"), ("Deepa", "d-rec")):
            people[name] = await register(client, email=f"{email}@example.com", display_name=name)
            # Resolution is limited to people the owner shares a conversation
            # with — a transcript name must not be able to assign work to a
            # stranger who happens to have that display name.
            await open_direct(client, owner, people[name]["user"]["id"])

        recording_id = await _a_finished_recording(
            owner_id=owner["user"]["id"],
            action_items=[
                {"what": "build the frontend", "who": "Bhavna", "due": "Friday"},
                {"what": "migrate the database", "who": "Chandra", "due": None},
                {"what": "handle the deployment", "who": "Deepa", "due": None},
            ],
        )

        async with session_scope() as db:
            created = await ObligationEngine(db, FakeLlm()).read_recording(recording_id)

        assert len(created) == 3
        assert {o.owner_id for o in created} == {p["user"]["id"] for p in people.values()}
        assert all(o.source_kind == "recording" for o in created)
        # `waiting_for_response`, which is where this assertion started.
        #
        # `suggested`, and this value has now been three things. It was the
        # confirmation gate, when the model proposed and the person confirmed.
        # Then it was gone, and these rows were born live and chasing — for
        # one deploy, three colleagues were nagged about a meeting they had
        # not agreed to anything in. It is back, meaning one thing only: a
        # task about somebody else, waiting on their Accept.
        #
        # So nothing is scheduled, which is asserted rather than inferred —
        # the whole value of the state is that `next_reminder_at` stays null.
        # What marks them as the product's doing rather than a person's is
        # `auto_created_at`, which is what the recorder's undo reads.
        assert all(o.state == "suggested" for o in created)
        assert all(o.next_reminder_at is None for o in created)
        assert all(o.auto_created_at is not None for o in created)
        # Each one is answerable on its own — the independence that makes this
        # worth more than three lines of summary text.
        assert len({o.id for o in created}) == 3

    async def test_two_tasks_for_one_person_are_two_obligations(self, client: AsyncClient) -> None:
        """The case the uniqueness guard had to be widened for.

        Keying it on the recording and the owner alone would have kept the
        first task and silently dropped the second — in a meeting, routine.
        """
        owner = await register(client, email="o-rec2@example.com", display_name="Anil")
        b = await register(client, email="b-rec2@example.com", display_name="Bhavna")
        await open_direct(client, owner, b["user"]["id"])

        recording_id = await _a_finished_recording(
            owner_id=owner["user"]["id"],
            action_items=[
                {"what": "build the frontend", "who": "Bhavna", "due": None},
                {"what": "write the tests", "who": "Bhavna", "due": None},
            ],
        )
        async with session_scope() as db:
            created = await ObligationEngine(db, FakeLlm()).read_recording(recording_id)

        assert len(created) == 2
        assert {o.task for o in created} == {"build the frontend", "write the tests"}

    async def test_the_same_recording_read_twice_adds_nothing(self, client: AsyncClient) -> None:
        owner = await register(client, email="o-rec3@example.com", display_name="Anil")
        b = await register(client, email="b-rec3@example.com", display_name="Bhavna")
        await open_direct(client, owner, b["user"]["id"])
        recording_id = await _a_finished_recording(
            owner_id=owner["user"]["id"],
            action_items=[{"what": "build the frontend", "who": "Bhavna", "due": None}],
        )

        async with session_scope() as db:
            engine = ObligationEngine(db, FakeLlm())
            first = await engine.read_recording(recording_id)
            second = await engine.read_recording(recording_id)

        assert len(first) == 1
        assert second == []

    async def test_a_task_nobody_was_named_for_stays_with_the_owner(
        self, client: AsyncClient
    ) -> None:
        """Their meeting, their action item.

        Not an assignment — there is nobody to assign it to — so it is a
        promise, with no assigner and no waiting-for-response nudges. Dropping
        it instead would lose the most common kind of action item there is.
        """
        owner = await register(client, email="o-rec4@example.com", display_name="Anil")
        recording_id = await _a_finished_recording(
            owner_id=owner["user"]["id"],
            action_items=[{"what": "send the deck round", "who": None, "due": None}],
        )
        async with session_scope() as db:
            created = await ObligationEngine(db, FakeLlm()).read_recording(recording_id)

        assert len(created) == 1
        assert created[0].owner_id == owner["user"]["id"]
        assert created[0].assigner_id is None
        assert created[0].kind == "promise"
        # A suggestion until the owner confirms it; see the note above.
        assert created[0].auto_created_at is not None

    async def test_a_stranger_cannot_be_given_work_by_a_transcript(
        self, client: AsyncClient
    ) -> None:
        """A display name is not an authorisation.

        The person called Bhavna here shares no conversation with the owner, so
        the item stays the owner's rather than appearing on a stranger's list.
        """
        owner = await register(client, email="o-rec5@example.com", display_name="Anil")
        await register(client, email="stranger-rec5@example.com", display_name="Bhavna")
        recording_id = await _a_finished_recording(
            owner_id=owner["user"]["id"],
            action_items=[{"what": "build the frontend", "who": "Bhavna", "due": None}],
        )
        async with session_scope() as db:
            created = await ObligationEngine(db, FakeLlm()).read_recording(recording_id)

        assert len(created) == 1
        assert created[0].owner_id == owner["user"]["id"]

    async def test_an_unfinished_recording_is_not_read(self, client: AsyncClient) -> None:
        owner = await register(client, email="o-rec6@example.com", display_name="Anil")
        recording_id = await _a_finished_recording(
            owner_id=owner["user"]["id"],
            action_items=[{"what": "build the frontend", "who": None, "due": None}],
            status="transcribing",
        )
        async with session_scope() as db:
            assert await ObligationEngine(db, FakeLlm()).read_recording(recording_id) == []

    async def test_a_spoken_deadline_becomes_a_real_one(self, client: AsyncClient) -> None:
        owner = await register(client, email="o-rec7@example.com", display_name="Anil")
        recording_id = await _a_finished_recording(
            owner_id=owner["user"]["id"],
            action_items=[
                {
                    "what": "send the deck round",
                    "who": None,
                    "due": "Friday at 5",
                    "due_at": TOMORROW.isoformat(),
                }
            ],
        )
        async with session_scope() as db:
            created = await ObligationEngine(db, FakeLlm()).read_recording(recording_id)

        assert created[0].deadline_at is not None
        assert created[0].deadline_text == "Friday at 5"
        # Kept, and now acted on. `due_at` was added beside the words so
        # the confirm card could show "by Friday at 5" rather than asking
        # somebody to type it again; there is no card, and the deadline goes
        # straight into the schedule.
        #
        # This asserted `next_reminder_at is None`, on the grounds that a
        # suggestion which already had one would nag about a task nobody had
        # agreed to. Nothing is a suggestion now, so a task with a deadline
        # being scheduled is the point rather than the hazard — and the
        # hazard it guarded is covered by undo and by "Not a task".
        assert created[0].auto_created_at is not None
        assert created[0].next_reminder_at is not None


async def db_state(obligation_id: str) -> str:
    async with session_scope() as db:
        found = await db.get(Obligation, obligation_id)
        assert found is not None
        return str(found.state)


class TestTheClock:
    async def test_a_passed_deadline_becomes_overdue(self, client: AsyncClient) -> None:
        a = await register(client, email="a-clk1@example.com", display_name="A")
        b = await register(client, email="b-clk1@example.com", display_name="B")
        past = dt.datetime.now(dt.UTC) - dt.timedelta(hours=1)

        async with session_scope() as db:
            created = await ObligationService(db).create(
                kind="promise",
                owner_id=b["user"]["id"],
                assigner_id=a["user"]["id"],
                task="ship it",
                source_kind="message",
                source_id="msg-clk1",
                deadline_at=past,
                confidence=0.9,
                now=past - dt.timedelta(hours=2),
            )
            assert created is not None
            obligation_id = created.id

        async with session_scope() as db:
            counts, _ = await ObligationEngine(db, FakeLlm()).sweep(settings=get_settings())
        assert counts["overdue"] >= 1

        async with session_scope() as db:
            found = await db.get(Obligation, obligation_id)
            assert found is not None
            assert found.state == "overdue"

    async def test_an_unanswered_assignment_is_not_given_up_on(self, client: AsyncClient) -> None:
        """This asserted `unacknowledged` after four nudges, and it was wrong.

        The reasoning was that nagging for ever is how an assistant gets
        muted, and `unacknowledged` kept the row visible to the person who
        asked while it stopped pestering the person who never replied.

        What it actually did was decide, on a counter, that an unanswered
        question had stopped mattering — and the person who asked was told
        once, as an escalation, and then nothing. The common case is not
        somebody refusing: it is somebody who read the message on a bus. Four
        nudges over two hours and then permanent silence loses the question.

        So there is no cap. The exits are a reply or the asker calling it off,
        both of which are somebody's decision rather than a counter running
        out — and forty nudges in, the row is still `waiting_for_response`
        with a next one scheduled.
        """
        a = await register(client, email="a-clk2@example.com", display_name="A")
        b = await register(client, email="b-clk2@example.com", display_name="B")
        long_ago = dt.datetime.now(dt.UTC) - dt.timedelta(days=1)

        async with session_scope() as db:
            created = await ObligationService(db).create(
                kind="assignment",
                owner_id=b["user"]["id"],
                assigner_id=a["user"]["id"],
                task="complete this task",
                source_kind="message",
                source_id="msg-clk2",
                confidence=0.9,
                now=long_ago,
            )
            assert created is not None
            # Far past what used to be the cap, so this cannot pass by
            # accident on a lower one.
            created.reminder_count = 40
            obligation_id = created.id

        async with session_scope() as db:
            await ObligationEngine(db, FakeLlm()).sweep(settings=get_settings())

        async with session_scope() as db:
            found = await db.get(Obligation, obligation_id)
            assert found is not None
            assert found.state == "waiting_for_response"
            assert found.next_reminder_at is not None

    async def test_delivery_is_still_switched_off_by_default(self, client: AsyncClient) -> None:
        """The deployed arrangement, pinned.

        Everything behind this switch is built and tested — delivery, quiet
        hours, escalation, and the corpus in `test_obligation_safety.py` that
        makes "ordinary conversation nudges nobody" a tested claim. The switch
        itself is deliberately untouched: flipping it is the moment real phones
        start buzzing, and that is chosen rather than inherited from a merge.

        Asserted rather than assumed, because a default that drifted on by
        accident would start nudging everybody and stop the reminders they
        currently rely on, in one deploy, with nothing anywhere saying so.
        """
        assert get_settings().obligations_notify is False

    async def test_the_sweep_still_moves_state_with_delivery_off(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Turning it off is a complete revert, not a broken engine.

        The states and the schedule were always safe to compute — that is what
        ran for two phases. Only the delivery half is switched.
        """
        from tests.test_obligations import NOW, an_assignment

        a = await register(client, email="a-sw@example.com", display_name="A")
        b = await register(second_device, email="b-sw@example.com", display_name="B")
        obligation_id = await an_assignment(
            assigner=a["user"]["id"], owner=b["user"]["id"], source_id="msg-switch"
        )

        async with session_scope() as db:
            counts, nudges = await ObligationEngine(db, FakeLlm()).sweep(
                settings=get_settings().model_copy(update={"obligations_notify": False}),
                now=NOW + dt.timedelta(days=30),
            )

        assert nudges == []
        assert any(counts.values()), "the sweep should still have done its other job"
        assert (await db_state(obligation_id)) != "waiting_for_response" or counts["nudged"]

    async def test_a_finished_obligation_is_never_swept(self, client: AsyncClient) -> None:
        a = await register(client, email="a-clk4@example.com", display_name="A")
        b = await register(client, email="b-clk4@example.com", display_name="B")
        past = dt.datetime.now(dt.UTC) - dt.timedelta(hours=1)

        async with session_scope() as db:
            service = ObligationService(db)
            created = await service.create(
                kind="promise",
                owner_id=b["user"]["id"],
                assigner_id=a["user"]["id"],
                task="ship it",
                source_kind="message",
                source_id="msg-clk4",
                deadline_at=past,
                confidence=0.9,
                now=past - dt.timedelta(hours=2),
            )
            assert created is not None
            await service.apply(created, "completed", actor="person", now=past)
            obligation_id = created.id

        async with session_scope() as db:
            await ObligationEngine(db, FakeLlm()).sweep(settings=get_settings())

        async with session_scope() as db:
            found = await db.get(Obligation, obligation_id)
            assert found is not None
            assert found.state == "completed"


class TestTheApi:
    async def test_both_sides_of_the_question(self, client: AsyncClient) -> None:
        a = await register(client, email="a-api1@example.com", display_name="A")
        b = await register(client, email="b-api1@example.com", display_name="B")
        conversation = await open_direct(client, a, b["user"]["id"])
        message_id = await say(client, a, conversation["id"], "Please complete this task by 11")
        await read(message_id, FakeLlm(an_assignment()))

        # B owes it.
        mine = await client.get("/v1/obligations?role=mine", headers=auth_headers(b))
        assert mine.status_code == 200, mine.text
        assert len(mine.json()["obligations"]) == 1

        # A is owed it. This is the question the old model could not express.
        theirs = await client.get("/v1/obligations?role=theirs", headers=auth_headers(a))
        assert theirs.status_code == 200
        assert len(theirs.json()["obligations"]) == 1

        # And neither sees it from the other side.
        empty = await client.get("/v1/obligations?role=theirs", headers=auth_headers(b))
        assert empty.json()["obligations"] == []

    async def test_the_detail_view_explains_itself(self, client: AsyncClient) -> None:
        a = await register(client, email="a-api2@example.com", display_name="A")
        b = await register(client, email="b-api2@example.com", display_name="B")
        conversation = await open_direct(client, a, b["user"]["id"])
        message_id = await say(client, a, conversation["id"], "Please complete this task by 11")
        await read(message_id, FakeLlm(an_assignment()))
        obligation_id = (await obligations_in(conversation["id"]))[0].id

        response = await client.get(f"/v1/obligations/{obligation_id}", headers=auth_headers(b))
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["evidence"] == "Please complete this task by tomorrow at 11:00 AM"
        assert [e["event"] for e in body["events"]] == ["assigned"]

    async def test_a_stranger_gets_a_404(self, client: AsyncClient) -> None:
        """Not a 403: confirming the id exists is itself a leak."""
        a = await register(client, email="a-api3@example.com", display_name="A")
        b = await register(client, email="b-api3@example.com", display_name="B")
        intruder = await register(client, email="x-api3@example.com", display_name="X")
        conversation = await open_direct(client, a, b["user"]["id"])
        message_id = await say(client, a, conversation["id"], "Please complete this task by 11")
        await read(message_id, FakeLlm(an_assignment()))
        obligation_id = (await obligations_in(conversation["id"]))[0].id

        response = await client.get(
            f"/v1/obligations/{obligation_id}", headers=auth_headers(intruder)
        )
        assert response.status_code == 404

    async def test_a_person_can_overrule_the_model(self, client: AsyncClient) -> None:
        """Complete, snooze, cancel, reassign — all of them one call.

        A system that reads intent out of chat will sometimes be wrong, and the
        repair has to be a tap rather than a support conversation.
        """
        a = await register(client, email="a-api4@example.com", display_name="A")
        b = await register(client, email="b-api4@example.com", display_name="B")
        c = await register(client, email="c-api4@example.com", display_name="C")
        conversation = await open_direct(client, a, b["user"]["id"])

        async def a_fresh_one(tag: str, *, accepted: bool = False) -> str:
            """One assignment to B, optionally with B's Accept already in.

            Everything A types about B now arrives `suggested` and chases
            nobody until B answers — so a test about overruling has to say
            which side of that tap it is on. Snoozing is the one action that
            only makes sense after it: there is nothing to quiet before.
            """
            message_id = await say(client, a, conversation["id"], f"Please complete {tag} by 11")
            await read(message_id, FakeLlm(an_assignment(task=f"task {tag}")))
            async with session_scope() as db:
                found = await db.scalar(
                    select(Obligation).where(Obligation.source_id == message_id)
                )
                assert found is not None
                obligation_id: str = found.id
            if accepted:
                taken = await client.post(
                    f"/v1/obligations/{obligation_id}/accept", headers=auth_headers(b)
                )
                assert taken.status_code == 200, taken.text
            return obligation_id

        snoozed = await client.post(
            f"/v1/obligations/{await a_fresh_one('one', accepted=True)}/snooze",
            json={"minutes": 60},
            headers=auth_headers(b),
        )
        assert snoozed.status_code == 200, snoozed.text
        assert snoozed.json()["state"] == "accepted"

        # And refused before the tap, because there is nothing to quiet: a
        # task waiting on an answer is not reminding anybody.
        too_early = await client.post(
            f"/v1/obligations/{await a_fresh_one('nine')}/snooze",
            json={"minutes": 60},
            headers=auth_headers(b),
        )
        assert too_early.status_code == 422, too_early.text

        done = await client.post(
            f"/v1/obligations/{await a_fresh_one('two')}/complete", headers=auth_headers(b)
        )
        assert done.json()["state"] == "completed"

        dropped = await client.post(
            f"/v1/obligations/{await a_fresh_one('three')}/cancel", headers=auth_headers(a)
        )
        assert dropped.json()["state"] == "cancelled"

        moved = await client.post(
            f"/v1/obligations/{await a_fresh_one('four')}/reassign",
            json={"owner_id": c["user"]["id"]},
            headers=auth_headers(a),
        )
        assert moved.status_code == 200, moved.text
        assert moved.json()["owner_id"] == c["user"]["id"]
        assert moved.json()["state"] == "waiting_for_response"

    async def test_a_meetings_obligations_hang_off_the_recording(self, client: AsyncClient) -> None:
        owner = await register(client, email="o-api5@example.com", display_name="Anil")
        b = await register(client, email="b-api5@example.com", display_name="Bhavna")
        await open_direct(client, owner, b["user"]["id"])
        recording_id = await _a_finished_recording(
            owner_id=owner["user"]["id"],
            action_items=[
                {"what": "build the frontend", "who": "Bhavna", "due": None},
                {"what": "send the deck round", "who": None, "due": None},
            ],
        )
        async with session_scope() as db:
            await ObligationEngine(db, FakeLlm()).read_recording(recording_id)

        response = await client.get(
            f"/v1/recordings/{recording_id}/obligations", headers=auth_headers(owner)
        )
        assert response.status_code == 200, response.text
        rows = response.json()["obligations"]
        assert len(rows) == 2
        # Including the one that is somebody else's — it is the owner's meeting
        # and chasing it is the point.
        assert {r["owner_id"] for r in rows} == {owner["user"]["id"], b["user"]["id"]}

    async def test_somebody_elses_recording_is_a_404(self, client: AsyncClient) -> None:
        owner = await register(client, email="o-api6@example.com", display_name="Anil")
        intruder = await register(client, email="x-api6@example.com", display_name="X")
        recording_id = await _a_finished_recording(
            owner_id=owner["user"]["id"],
            action_items=[{"what": "build the frontend", "who": None, "due": None}],
        )
        response = await client.get(
            f"/v1/recordings/{recording_id}/obligations", headers=auth_headers(intruder)
        )
        assert response.status_code == 404


async def _a_group(client: AsyncClient, owner: dict[str, Any], member_ids: list[str]) -> str:
    """A group with assist switched on.

    Groups are not read by default — that is its own protection, asked for
    rather than assumed — so the tests that are about name resolution turn it
    on explicitly instead of accidentally testing the default.
    """
    response = await client.post(
        "/v1/groups",
        json={"title": "Standup", "member_ids": member_ids},
        headers=auth_headers(owner),
    )
    assert response.status_code == 201, response.text
    group_id = str(response.json()["id"])
    async with session_scope() as db:
        conversation = await db.get(Conversation, group_id)
        assert conversation is not None
        conversation.assist_enabled = True
    return group_id


async def _a_finished_recording(
    *, owner_id: str, action_items: list[dict[str, Any]], status: str = "ready"
) -> str:
    """A recording as the transcription job leaves it."""
    from toktok.core.ids import new_id

    async with session_scope() as db:
        recording = Recording(
            id=new_id(),
            owner_id=owner_id,
            kind="meeting",
            title="Sprint planning",
            status=status,
            language="en-IN",
            transcript="...",
            summary="We divided the work.",
            key_points=[],
            action_items=action_items,
        )
        db.add(recording)
        await db.flush()
        return recording.id

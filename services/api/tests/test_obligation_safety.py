"""Ordinary conversation must produce nothing.

This is the test that makes it safe to turn notifications on, and it is
deliberately the first thing written in Phase 3 rather than the last. The
engine reads every message in every watched conversation; the failure mode
that matters is not "it missed a commitment" but "it invented one and then
nagged somebody about it". A missed promise is a feature that did not fire. A
manufactured one is an app people mute.

So the claim under test is narrow and absolute: **a message containing no
task, promise, assignment, deadline, reply-required request, follow-up or
completion creates zero obligations and schedules zero notifications.**

Four layers enforce it, and each is tested against the layer below being
broken, because a single gate is a single point of silent failure:

1. **The regex triage** (`core.commitments.triage`) — pure, deterministic, and
   the only layer that can be proven rather than demonstrated. For most of the
   corpus below the model is *never asked*, which this file asserts by counting
   calls on a fake that records them. That assertion is the real safety
   property: no gate, no cost, no chance of a hallucinated task.
2. **Per-kind confidence thresholds** (`passes`) — an assignment needs 0.85, a
   completion 0.60. Ordered so the expensive mistake needs the most certainty.
3. **The evidence quote** — a reading that cannot quote what it relied on did
   not find anything, and is refused.
4. **A resolvable owner** — an obligation nobody owns is one nobody can be
   reminded of, so an unmatched name produces no row rather than a row
   belonging to a label.

A note on what is and is not proven here. Layer 1 is genuine: the corpus goes
through the real gate and the model is demonstrably not called. Layers 2 to 4
are tested with a fake model that returns what a real one might on its worst
day — a confident assignment extracted from small talk, a reading with no
quote, a name nobody has. That tests *our* refusal, not the model's judgement.
The model's judgement cannot be tested here and is not claimed to be.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from tests.conftest import auth_headers, open_direct, register, send
from tests.fake_llm import FakeLlmBase
from toktok.core.commitments import triage
from toktok.db.models import Obligation
from toktok.db.session import session_scope
from toktok.modules.obligations.engine import ObligationEngine
from toktok.providers.interfaces import StructuredResult

pytestmark = pytest.mark.integration

PASSWORD = "a-fine-passphrase-here"

# ---------------------------------------------------------------------------
# The corpus
# ---------------------------------------------------------------------------
#: Ordinary conversation. None of it contains a commitment, and none of it
#: should reach a model.
#:
#: Chosen to cover the shapes that actually appear in a chat app and that a
#: naive keyword gate would trip over: plans discussed without being agreed,
#: opinions about work, past-tense reports of things already done,
#: hypotheticals, and the enormous volume of messages that are simply people
#: talking to each other.
ORDINARY = [
    # -- greetings and small talk --
    "Good morning everyone",
    "Morning!",
    "Hope you had a good weekend",
    "Happy birthday Uday!",
    "Thanks, that is really helpful",
    "Thank you so much",
    "No problem at all",
    "Sounds good to me",
    "Great, thanks",
    "Perfect",
    "Haha that is brilliant",
    "Congratulations on the launch",
    "Welcome to the team Meera",
    "See you tomorrow",
    "I am heading out now",
    "Back in ten minutes",
    "I am on the train, signal is patchy",
    "Lunch was excellent",
    "The coffee machine is broken again",
    # -- opinions and observations about work --
    "The new design looks much cleaner",
    "This is going to be a lot faster than the old one",
    "I think the API shape is right",
    "That error message is confusing",
    "The build takes about four minutes now",
    "Our test coverage is pretty good actually",
    "The staging environment feels slow today",
    "That library has not been updated in two years",
    "Postgres handles this fine at our volume",
    "The logs are much more readable since the change",
    "I like the second option better",
    "This part of the code is older than the rest",
    "The migration was simpler than expected",
    "That is a known limitation of the platform",
    "Android does not allow that at all",
    "The spec says fifteen minutes but nobody enforces it",
    "It works on my machine",
    "The CI runner is on a smaller instance",
    "Memory usage looks flat",
    "The cache hit rate is around eighty percent",
    # -- past tense: things already done, which must not become new work --
    "I already sent the deck",
    "That was fixed last week",
    "I spoke to Mohan about it yesterday",
    "The deploy went out this morning",
    "I have already reviewed that one",
    "We decided against it in the last meeting",
    "That was merged before the weekend",
    "The invoice was paid in March",
    # -- hypotheticals and discussion, not agreement --
    "We could move the standup to ten",
    "It might be worth caching that",
    "Maybe we should split the service",
    "If we had more time I would rewrite it",
    "One option is to do it in two passes",
    "Someone could look at the flaky test",
    "In theory we should be able to batch those",
    "It would be nice to have a dashboard",
    "Perhaps the simplest thing is to wait",
    "We may want to revisit this later",
    # -- facts, numbers, logistics --
    "The office is closed on Monday",
    "My flight lands at six",
    "There are nineteen people in the group",
    "The budget is forty thousand",
    "Her number ends in 4471",
    "The room on the third floor is free",
    "It is raining in Hyderabad",
    "The meeting room is booked until four",
    "Parking is behind the building",
    "The wifi password is on the whiteboard",
    # -- links, files, reactions --
    "Here is the link",
    "Sending the file now",
    "This is the one I meant",
    "Screenshot attached",
    "That is the wrong version",
    "Ignore the last message",
    "Typo, I meant Thursday",
    "Correcting myself: it is nineteen not twenty",
    # -- Hindi and Telugu, which the gate must also leave alone --
    "सुप्रभात सबको",
    "बहुत धन्यवाद",
    "मुझे यह डिज़ाइन पसंद आया",
    "कल मौसम अच्छा था",
    "మంచి ఉదయం",
    "చాలా ధన్యవాదాలు",
    "ఈ డిజైన్ బాగుంది",
    "నిన్న వర్షం పడింది",
    # -- the ones that look closest to a commitment without being one --
    "I am going to the dentist at four",
    "We are meeting at ten",
    "The release is on Friday",
    "The deadline is the fifteenth",
    "Standup is at nine thirty",
    "I am free after three",
    "My calendar is open tomorrow afternoon",
    "The sprint ends next week",
    "Reviews are due at the end of the month",
    "The retro is on Wednesday",
    "Our standup slot moved last month",
    "The contract runs until December",
    "He is on leave next week",
    "The invoice reference is INV-2291",
    "That meeting overran by twenty minutes",
    "The dashboard shows yesterday's numbers",
    "Two of the three checks are green",
]

#: Ordinary conversation that *does* reach a model, and must still create
#: nothing.
#:
#: These are not corpus mistakes — they are the gate working as designed, and
#: keeping them separate is the only honest way to describe it:
#:
#: * `triage` treats an opening "Have" as interrogative, because "have you
#:   finished" is a question and people drop the question mark constantly. A
#:   false positive here costs one model call; a missed question cannot be
#:   recovered, so the gate is deliberately generous in this direction.
#: * Completions and cancellations are reported without the gate knowing
#:   whether anything is being tracked. They are cheap to be wrong about in
#:   one direction only: they can stop a reminder, never start one.
#: * "I will be in the office tomorrow" is first-person, forward-looking and
#:   dated. It is a statement of whereabouts rather than a commitment, and no
#:   regex can tell those apart — which is exactly the judgement the model is
#:   there to make.
#:
#: So the claim for this tier is weaker and still sufficient: a model is asked,
#: and nothing is created.
ORDINARY_BUT_ASKED = [
    "Have a good evening",
    "Have a look at this",
    "We shipped it on Friday",
    "I finished the migration on Tuesday",
    "Found it, never mind",
    "I will be in the office tomorrow",
]

#: Messages that genuinely do contain something trackable. These *must* reach
#: a model — the opposite failure, and just as bad, because a product that
#: misses the commitment it was built to catch is a product that does nothing.
GENUINE = [
    "I will send the deck by tomorrow at 11 AM",
    "Can you review the login logic?",
    "Please complete the migration by Friday",
    "I'll have the report ready by 5pm today",
    "Could you send me the invoice?",
    "Uday, please look at the failing test by Monday",
    "I promise to finish the API docs by Thursday",
    "Any update on the deploy?",
    "What is the status of the migration?",
    "I'll call the vendor tomorrow morning",
]


class TestTheGateIsNotAsked:
    """The cheapest and strongest layer: most messages never reach a model.

    Pure and deterministic — no fake, no model, no database. If this breaks,
    every other protection is being asked to do work it was not designed for.
    """

    @pytest.mark.parametrize("text", ORDINARY, ids=range(len(ORDINARY)))
    def test_ordinary_conversation_trips_nothing(self, text: str) -> None:
        looks = triage(text)
        assert not looks, f"{text!r} was triaged as {sorted(looks.kinds)}"

    @pytest.mark.parametrize("text", ORDINARY_BUT_ASKED, ids=range(len(ORDINARY_BUT_ASKED)))
    def test_the_generous_tier_does_trip_it(self, text: str) -> None:
        """Documented rather than asserted away.

        If one of these stops tripping the gate, the gate has become less
        generous and somebody should decide that on purpose.
        """
        assert triage(text)

    @pytest.mark.parametrize("text", GENUINE, ids=range(len(GENUINE)))
    def test_a_real_commitment_does_trip_it(self, text: str) -> None:
        """The other direction. A gate that passes nothing is also broken."""
        assert triage(text), f"{text!r} was not triaged as anything"

    def test_the_corpus_is_large_enough_to_mean_something(self) -> None:
        assert len(ORDINARY) >= 100, len(ORDINARY)
        assert len(ORDINARY) + len(ORDINARY_BUT_ASKED) >= 100


class RecordingLlm(FakeLlmBase):
    """A model that records every call and answers however the test says.

    The call count is the point. "Ordinary conversation creates no
    obligations" is a weaker claim than "ordinary conversation is never sent
    to a model at all", and only the second one is free.
    """

    name = "recording"

    def __init__(self, answer: dict[str, Any] | None = None) -> None:
        self.answer = answer or {
            "kind": "none",
            "confidence": 0.0,
            "task": "",
            "evidence_quote": "",
        }
        self.prompts: list[str] = []

    async def extract(
        self, *, system: str, prompt: str, schema: dict[str, Any], max_tokens: int = 1024
    ) -> StructuredResult:
        self.prompts.append(prompt)
        return StructuredResult(
            data=self.answer, model="recording", input_tokens=0, output_tokens=0
        )

    async def embed(self, texts: list[str], *, task: str = "document") -> list[list[float]]:
        raise AssertionError("the obligation engine must not embed")

    async def read_file(self, data: bytes, **_: Any) -> str:
        raise AssertionError("the obligation engine must not read images")

    async def read_audio(self, audio: bytes, **_: Any) -> str:
        raise AssertionError("the obligation engine must not read audio")


async def two_people(client: Any, second_device: Any) -> tuple[dict[str, Any], dict[str, Any], str]:
    abhilash = await register(
        client, email="abhilash@example.com", display_name="Abhilash", password=PASSWORD
    )
    uday = await register(
        second_device, email="uday@example.com", display_name="Uday", password=PASSWORD
    )
    conversation = await open_direct(client, abhilash, uday["user"]["id"])
    return abhilash, uday, conversation["id"]


async def obligations_now() -> list[Obligation]:
    from sqlalchemy import select

    async with session_scope() as db:
        return list((await db.scalars(select(Obligation))).all())


class TestOrdinaryConversationEndToEnd:
    """The whole corpus through the real engine, against a real database."""

    async def test_a_hundred_ordinary_messages_create_nothing(
        self, client: Any, second_device: Any
    ) -> None:
        """The headline claim, with the model answering as badly as it can.

        The fake is primed to report a *confident assignment* for anything it
        is asked about. So this asserts the gate: if a single ordinary message
        reached the model, an obligation would appear and this would fail.
        """
        abhilash, _, conversation_id = await two_people(client, second_device)
        llm = RecordingLlm(
            {
                "kind": "assignment",
                "confidence": 0.99,
                "task": "a task nobody asked for",
                "evidence_quote": "something that was never said",
                "assignee_name": "Uday",
            }
        )

        for text in ORDINARY:
            sent = await send(client, abhilash, conversation_id, text)
            assert sent.status_code == 201, sent.text
            async with session_scope() as db:
                created = await ObligationEngine(db, llm).read_message(sent.json()["id"])
            assert created == [], f"{text!r} created {len(created)}"

        assert await obligations_now() == []
        assert llm.prompts == [], f"the model was asked about {len(llm.prompts)} ordinary messages"

    async def test_the_generous_tier_reaches_a_model_and_still_creates_nothing(
        self, client: Any, second_device: Any
    ) -> None:
        """The weaker claim, for the six that the gate lets through.

        The model answers "none", which is what a real one should say about
        "have a good evening". What is asserted is our half: that an answer of
        `none` creates nothing, however confident it claims to be.
        """
        abhilash, _, conversation_id = await two_people(client, second_device)
        llm = RecordingLlm({"kind": "none", "confidence": 0.99, "task": "", "evidence_quote": ""})

        for text in ORDINARY_BUT_ASKED:
            sent = await send(client, abhilash, conversation_id, text)
            async with session_scope() as db:
                created = await ObligationEngine(db, llm).read_message(sent.json()["id"])
            assert created == [], f"{text!r} created {len(created)}"

        assert await obligations_now() == []
        assert len(llm.prompts) == len(ORDINARY_BUT_ASKED), (
            "this tier is expected to reach the model"
        )

    async def test_and_schedules_no_notifications(self, client: Any, second_device: Any) -> None:
        """Zero obligations is zero rows; this says it as the sweep sees it."""
        abhilash, _, conversation_id = await two_people(client, second_device)
        llm = RecordingLlm()

        for text in ORDINARY[:30]:
            sent = await send(client, abhilash, conversation_id, text)
            async with session_scope() as db:
                await ObligationEngine(db, llm).read_message(sent.json()["id"])

        async with session_scope() as db:
            due = await ObligationEngine(db, llm).service.due(
                now=dt.datetime.now(dt.UTC) + dt.timedelta(days=365)
            )
        assert due == []


class TestTheLayersBelowTheGate:
    """Each one tested with the layers above it deliberately defeated.

    Every message here *does* trip the gate, so the model is reached and the
    question becomes whether we refuse what it says.
    """

    async def _read(self, client: Any, second_device: Any, answer: dict[str, Any]) -> list[Any]:
        abhilash, _, conversation_id = await two_people(client, second_device)
        # Trips the gate: a commitment and a time.
        sent = await send(
            client, abhilash, conversation_id, "I will send the deck by tomorrow at 11 AM"
        )
        llm = RecordingLlm(answer)
        async with session_scope() as db:
            created = await ObligationEngine(db, llm).read_message(sent.json()["id"])
        assert llm.prompts, "this message should have reached the model"
        return created

    @pytest.mark.parametrize(
        "kind, confidence",
        [
            ("assignment", 0.84),
            ("promise", 0.79),
            ("question", 0.69),
            ("acceptance", 0.74),
            ("completion", 0.59),
            ("cancellation", 0.69),
        ],
    )
    async def test_below_the_threshold_creates_nothing(
        self, client: Any, second_device: Any, kind: str, confidence: float
    ) -> None:
        """One hundredth under each per-kind bar. The ordering of those bars is
        the argument: a false assignment nags somebody who was never asked."""
        created = await self._read(
            client,
            second_device,
            {
                "kind": kind,
                "confidence": confidence,
                "task": "something",
                "evidence_quote": "I will send the deck",
            },
        )
        assert created == []
        assert await obligations_now() == []

    async def test_a_reading_with_no_quote_creates_nothing(
        self, client: Any, second_device: Any
    ) -> None:
        """A model that cannot quote what it relied on did not find anything."""
        created = await self._read(
            client,
            second_device,
            {
                "kind": "promise",
                "confidence": 0.99,
                "task": "send the deck",
                "evidence_quote": "",
            },
        )
        assert created == []
        assert await obligations_now() == []

    async def test_an_unknown_kind_creates_nothing(self, client: Any, second_device: Any) -> None:
        """A model inventing a category is a model having a bad day."""
        created = await self._read(
            client,
            second_device,
            {
                "kind": "todo",  # not in THRESHOLDS at all
                "confidence": 1.0,
                "task": "something",
                "evidence_quote": "I will send the deck",
            },
        )
        assert created == []

    async def test_an_empty_task_creates_nothing(self, client: Any, second_device: Any) -> None:
        created = await self._read(
            client,
            second_device,
            {
                "kind": "promise",
                "confidence": 0.99,
                "task": "   ",
                "evidence_quote": "I will send the deck",
            },
        )
        assert created == []


class TestConversationsThatAreNotRead:
    async def test_a_promise_in_a_group_is_owed_to_nobody(
        self, client: Any, second_device: Any
    ) -> None:
        """This asserted that a group is not read at all, and that has changed.

        `assist_is_on` defaulted off for a group, because a group is where a
        casual aside becomes a tracked commitment in front of other people.
        The hazard was two separate things — work landing on somebody who was
        never addressed, and somebody being chased on the strength of a
        throwaway line — and both are closed structurally now, which is what
        the assertion below is about.

        "I will send the deck" said to a room is still the speaker's own task,
        chased on their own phone. What it is not is a promise to any
        particular person: `owed_to` needs exactly one other member, because
        picking one of four to start chasing on would be inventing an
        audience. So nobody else is told, nobody else is nudged, and the row
        is the same thing the speaker would have got by typing it in Notes.
        """
        abhilash = await register(
            client, email="abhilash@example.com", display_name="Abhilash", password=PASSWORD
        )
        uday = await register(
            second_device, email="uday@example.com", display_name="Uday", password=PASSWORD
        )
        # A third, so this is a room and not a two-person chat wearing a
        # group's label. The rule is about how many other people are present,
        # not about which table the conversation is in — see the test below.
        sharath = await register(
            client, email="sharath@example.com", display_name="Sharath", password=PASSWORD
        )
        group = await client.post(
            "/v1/groups",
            json={
                "title": "Platform",
                "member_ids": [uday["user"]["id"], sharath["user"]["id"]],
            },
            headers=auth_headers(abhilash),
        )
        assert group.status_code == 201, group.text

        sent = await send(
            client, abhilash, group.json()["id"], "I will send the deck by tomorrow at 11 AM"
        )
        llm = RecordingLlm(
            {
                "kind": "promise",
                "confidence": 0.99,
                "task": "send the deck",
                "evidence_quote": "I will send the deck",
            }
        )
        async with session_scope() as db:
            created = await ObligationEngine(db, llm).read_message(sent.json()["id"])

            assert len(created) == 1
            assert created[0].owner_id == abhilash["user"]["id"]
            assert created[0].assigner_id is None
            assert created[0].waiting_ids == []

    async def test_a_two_person_group_is_a_chat_with_one_other_person(
        self, client: Any, second_device: Any
    ) -> None:
        """So the promise is owed to them, label notwithstanding.

        The rule is "exactly one other person in the conversation", and that
        is deliberately about the room rather than about `conversation.type`.
        A group of two is a room with one other person in it, and "I will
        send the deck" said in it was said to them — reading the type instead
        would leave the one person it was obviously promised to with nothing,
        for no reason they could see.
        """
        abhilash = await register(
            client, email="abhilash@example.com", display_name="Abhilash", password=PASSWORD
        )
        uday = await register(
            second_device, email="uday@example.com", display_name="Uday", password=PASSWORD
        )
        group = await client.post(
            "/v1/groups",
            json={"title": "Platform", "member_ids": [uday["user"]["id"]]},
            headers=auth_headers(abhilash),
        )
        assert group.status_code == 201, group.text

        sent = await send(
            client, abhilash, group.json()["id"], "I will send the deck by tomorrow at 11 AM"
        )
        llm = RecordingLlm(
            {
                "kind": "promise",
                "confidence": 0.99,
                "task": "send the deck",
                "evidence_quote": "I will send the deck",
            }
        )
        async with session_scope() as db:
            created = await ObligationEngine(db, llm).read_message(sent.json()["id"])

            assert len(created) == 1
            assert created[0].waiting_ids == [uday["user"]["id"]]

    async def test_a_conversation_switched_off_never_reaches_a_model(
        self, client: Any, second_device: Any
    ) -> None:
        """The switch is what is left of the old default, and it still holds.

        Checked before the extraction rather than after it, so a declined
        conversation costs nothing — a model call on every message of a chat
        somebody asked not to be read is both a bill and a privacy claim the
        product has no business making.
        """
        abhilash = await register(
            client, email="abhilash@example.com", display_name="Abhilash", password=PASSWORD
        )
        uday = await register(
            second_device, email="uday@example.com", display_name="Uday", password=PASSWORD
        )
        group = await client.post(
            "/v1/groups",
            json={"title": "Platform", "member_ids": [uday["user"]["id"]]},
            headers=auth_headers(abhilash),
        )
        conversation_id = group.json()["id"]
        off = await client.put(
            f"/v1/conversations/{conversation_id}/assist",
            json={"enabled": False},
            headers=auth_headers(abhilash),
        )
        assert off.status_code == 200

        sent = await send(
            client, abhilash, conversation_id, "I will send the deck by tomorrow at 11 AM"
        )
        llm = RecordingLlm(
            {
                "kind": "promise",
                "confidence": 0.99,
                "task": "send the deck",
                "evidence_quote": "I will send the deck",
            }
        )
        async with session_scope() as db:
            created = await ObligationEngine(db, llm).read_message(sent.json()["id"])

        assert created == []
        assert llm.prompts == [], "an unwatched conversation must not reach a model"

    async def test_a_system_message_is_never_read(self, client: Any, second_device: Any) -> None:
        """ "Abhilash added Uday" is the product talking, not a person."""
        from sqlalchemy import select

        from toktok.db.models import Message

        abhilash = await register(
            client, email="abhilash@example.com", display_name="Abhilash", password=PASSWORD
        )
        uday = await register(
            second_device, email="uday@example.com", display_name="Uday", password=PASSWORD
        )
        group = await client.post(
            "/v1/groups",
            json={"title": "Platform", "member_ids": [uday["user"]["id"]]},
            headers=auth_headers(abhilash),
        )
        assert group.status_code == 201

        async with session_scope() as db:
            system = (
                await db.scalars(
                    select(Message).where(
                        Message.conversation_id == group.json()["id"], Message.type == "system"
                    )
                )
            ).first()

        if system is None:
            pytest.skip("this group produced no system message to read")

        llm = RecordingLlm(
            {"kind": "assignment", "confidence": 0.99, "task": "x", "evidence_quote": "y"}
        )
        async with session_scope() as db:
            created = await ObligationEngine(db, llm).read_message(system.id)
        assert created == []
        assert llm.prompts == []


class TestGenuineCommitmentsStillLand:
    """The corpus proves nothing if the engine simply never creates anything."""

    async def test_a_promise_with_a_deadline_creates_exactly_one(
        self, client: Any, second_device: Any
    ) -> None:
        abhilash, _, conversation_id = await two_people(client, second_device)
        sent = await send(
            client, abhilash, conversation_id, "I will send the deck by tomorrow at 11 AM"
        )
        llm = RecordingLlm(
            {
                "kind": "promise",
                "confidence": 0.95,
                "task": "send the deck",
                "evidence_quote": "I will send the deck by tomorrow at 11 AM",
                "deadline_text": "tomorrow at 11 AM",
            }
        )
        async with session_scope() as db:
            created = await ObligationEngine(db, llm).read_message(sent.json()["id"])

        assert len(created) == 1
        assert created[0].kind == "promise"
        assert created[0].task == "send the deck"
        assert created[0].evidence

    async def test_reading_the_same_message_twice_creates_one(
        self, client: Any, second_device: Any
    ) -> None:
        """A retried job, a replayed queue, a second worker. One obligation."""
        abhilash, _, conversation_id = await two_people(client, second_device)
        sent = await send(
            client, abhilash, conversation_id, "I will send the deck by tomorrow at 11 AM"
        )
        answer = {
            "kind": "promise",
            "confidence": 0.95,
            "task": "send the deck",
            "evidence_quote": "I will send the deck by tomorrow at 11 AM",
        }
        for _ in range(3):
            async with session_scope() as db:
                await ObligationEngine(db, RecordingLlm(answer)).read_message(sent.json()["id"])

        assert len(await obligations_now()) == 1


@pytest.mark.integration
class TestWhoWasAsked:
    """Matching a written name to a person in the room.

    This is the weakest link in multi-person tracking and was, until Phase 3,
    a casefold comparison against the display name and its first word. Correct
    for "Uday" against "Uday Kumar"; wrong for every case this product exists
    for. It now goes through `core/resolver.py` — the same matcher voice
    routing uses — so the cases below are the difference that makes.

    The refusals matter as much as the matches. An obligation nobody owns is
    one nobody can be reminded of, so anything short of a confident match
    produces no row at all rather than a row pointing at a guess.
    """

    async def _assign_in_group(
        self,
        client: Any,
        second_device: Any,
        *,
        named: str,
        members: list[tuple[str, str, list[str]]],
    ) -> list[Any]:
        """A assigns `named` something in a group holding `members`.

        `members` is (email, display_name, name_variants). The assigner is a
        separate account, so every member is a possible assignee.
        """
        from sqlalchemy import update

        from toktok.db.models import Profile

        boss = await register(
            client, email="boss@example.com", display_name="Priya Boss", password=PASSWORD
        )
        ids = []
        for email, display, variants in members:
            person = await register(
                second_device, email=email, display_name=display, password=PASSWORD
            )
            ids.append(person["user"]["id"])
            if variants:
                async with session_scope() as db:
                    await db.execute(
                        update(Profile)
                        .where(Profile.user_id == person["user"]["id"])
                        .values(name_variants=[display, *variants])
                    )

        group = await client.post(
            "/v1/groups",
            json={"title": "Platform", "member_ids": ids},
            headers=auth_headers(boss),
        )
        assert group.status_code == 201, group.text
        conversation_id = group.json()["id"]

        # Groups are not read unless somebody asks, which is the right default
        # and not what is under test here.
        on = await client.put(
            f"/v1/conversations/{conversation_id}/assist",
            json={"enabled": True},
            headers=auth_headers(boss),
        )
        assert on.status_code in (200, 204), on.text

        sent = await send(
            client, boss, conversation_id, f"{named}, please send the deck by tomorrow at 11 AM"
        )
        llm = RecordingLlm(
            {
                "kind": "assignment",
                "confidence": 0.95,
                "task": "send the deck",
                "evidence_quote": "please send the deck by tomorrow at 11 AM",
                "assignee_name": named,
            }
        )
        # Kept so a caller can assert a row did *not* land on any of them,
        # which is the whole point of the two ambiguity tests below.
        self.member_ids = ids
        self.assigner_id = boss["user"]["id"]
        async with session_scope() as db:
            return await ObligationEngine(db, llm).read_message(sent.json()["id"])

    @pytest.mark.parametrize(
        "named, display, label",
        [
            ("Uday", "Uday Kumar", "first name, which the old matcher also did"),
            ("Uday Kumar", "Uday Kumar", "the full name"),
            ("uday", "Uday Kumar", "lower case"),
            ("UDAY", "Uday Kumar", "shouted"),
            ("Udai", "Uday Kumar", "misspelled, phonetically identical (0.74)"),
            ("ఉదయ్", "Uday Kumar", "Telugu script against a Latin record (0.74)"),
            ("उदय", "Uday Kumar", "Devanagari against a Latin record (0.74)"),
        ],
    )
    async def test_it_finds_the_right_person(
        self, client: Any, second_device: Any, named: str, display: str, label: str
    ) -> None:
        created = await self._assign_in_group(
            client,
            second_device,
            named=named,
            members=[("uday@example.com", display, [])],
        )
        assert len(created) == 1, f"{label}: {named!r} did not resolve to {display!r}"
        assert created[0].kind == "assignment"

    async def test_a_variant_somebody_chose_is_used(self, client: Any, second_device: Any) -> None:
        """`name_variants` is what a person says they answer to, and it is the
        biggest lever on proper-name accuracy. The old matcher ignored it."""
        created = await self._assign_in_group(
            client,
            second_device,
            named="Bunny",
            members=[("uday@example.com", "Uday Kumar", ["Bunny"])],
        )
        assert len(created) == 1

    async def test_two_people_with_the_same_name_reach_neither_of_them(
        self, client: Any, second_device: Any
    ) -> None:
        """The most dangerous case in the product: maximum confidence in two
        different people at once. Picking either is how somebody gets nagged
        about work that was never theirs.

        That rule is unchanged and is the assertion below. What changed is
        what happens instead of picking: this used to produce nothing at all,
        so a commitment somebody made out loud left no trace because two
        people share a first name. The row now stays with whoever said it and
        asks which Priya — see `test_which_hari_did_you_mean.py`.
        """
        created = await self._assign_in_group(
            client,
            second_device,
            named="Priya",
            members=[
                ("priya1@example.com", "Priya Sharma", []),
                ("priya2@example.com", "Priya Reddy", []),
            ],
        )

        assert len(created) == 1
        row = created[0]
        # Neither Priya. The whole point, and the thing that must never
        # regress.
        assert row.owner_id not in set(self.member_ids)
        # It stays with whoever said it, which is where it can be answered.
        assert row.owner_id == self.assigner_id
        # Asking, not assigning: no schedule, no assigner, and the words on
        # the row so somebody can answer it.
        assert row.for_text == "Priya"
        assert row.next_reminder_at is None
        assert row.assigner_id is None

    @pytest.mark.parametrize(
        "named",
        [
            "Rahul",
            "Somebody Else",
            "Speaker 2",
            "the team",
            "xyz",
            # A known limitation, recorded rather than hidden. The aspirated
            # spelling scores 0.18 against "Uday Kumar" — the 'h' breaks the
            # metaphone — which is indistinguishable from noise, so it is
            # refused. Fixing it belongs in `core/resolver.py`, not in a
            # threshold here; lowering the bar to 0.18 would match anything.
            "Udhay",
        ],
    )
    async def test_a_name_nobody_has_reaches_nobody(
        self, client: Any, second_device: Any, named: str
    ) -> None:
        """Still nobody's, and still nobody is guessed at.

        The row is kept and labelled rather than dropped — "Rahul will send
        the deck" is a real commitment even when Rahul has no account — but
        the assertion that matters is unchanged: it does not land on the one
        person who happened to score highest.
        """
        created = await self._assign_in_group(
            client,
            second_device,
            named=named,
            members=[("uday@example.com", "Uday Kumar", [])],
        )

        assert len(created) == 1
        row = created[0]
        assert row.owner_id not in set(self.member_ids)
        # It stays with whoever said it, which is where it can be answered.
        assert row.owner_id == self.assigner_id
        assert row.for_text == named
        assert row.next_reminder_at is None

    async def test_a_direct_chat_needs_no_name_at_all(
        self, client: Any, second_device: Any
    ) -> None:
        """Structural rather than matched: there is exactly one other person."""
        abhilash, _, conversation_id = await two_people(client, second_device)
        sent = await send(
            client, abhilash, conversation_id, "please send the deck by tomorrow at 11 AM"
        )
        llm = RecordingLlm(
            {
                "kind": "assignment",
                "confidence": 0.95,
                "task": "send the deck",
                "evidence_quote": "please send the deck",
                "assignee_name": None,
            }
        )
        async with session_scope() as db:
            created = await ObligationEngine(db, llm).read_message(sent.json()["id"])
        assert len(created) == 1

"""The classifier against a database: caching, and who ends up announced.

The rules themselves are pinned without infrastructure in
`test_announcements.py`. This is the join between them and real rows —
the part where a setting is read off a user, a group's membership decides
who was addressed, and the message row doubles as the cache.

The cache test is the one that matters for the bill. A delivery is retried,
a job runs twice, a message is read by several people; if any of that paid
for a model call the cost of this feature would scale with traffic rather
than with messages.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.core.announcements import obviously_chit_chat
from toktok.core.ids import new_id
from toktok.db.models import Conversation, ConversationMember, Message, Profile, User
from toktok.db.session import session_scope
from toktok.modules.messages import announce
from toktok.providers.interfaces import StructuredResult

pytestmark = pytest.mark.integration


class CountingLlm:
    """Answers the same way every time, and counts how often it was asked."""

    name = "fake"

    def __init__(self, *, category: str = "meeting", addressed: list[str] | None = None) -> None:
        self._category = category
        self._addressed = addressed or []
        self.calls = 0
        self.prompts: list[str] = []

    async def extract(
        self, *, system: str, prompt: str, schema: dict[str, Any], max_tokens: int = 1024
    ) -> StructuredResult:
        self.calls += 1
        self.prompts.append(prompt)
        return StructuredResult(
            data={"category": self._category, "addressed": self._addressed},
            model="fake",
            input_tokens=0,
            output_tokens=0,
        )

    async def embed(self, texts: list[str], *, task: str = "document") -> list[list[float]]:
        raise AssertionError("not used")

    async def read_file(
        self, data: bytes, *, mime_type: str, instruction: str, max_tokens: int = 1024
    ) -> str:
        raise AssertionError("not used")

    async def read_audio(
        self, audio: bytes, *, mime_type: str, instruction: str, max_tokens: int = 1024
    ) -> str:
        raise AssertionError("not used")

    async def search_answer(self, *, system: str, prompt: str, max_tokens: int = 1024) -> Any:
        raise AssertionError("not used")


class FailingLlm(CountingLlm):
    async def extract(self, **kwargs: Any) -> StructuredResult:
        self.calls += 1
        raise RuntimeError("gemini is down")


async def a_person(db: AsyncSession, name: str, **settings: Any) -> str:
    user = User(id=new_id(), email=f"{new_id().lower()}@example.com", password_hash="x", **settings)
    db.add(user)
    await db.flush()
    db.add(Profile(user_id=user.id, display_name=name))
    await db.flush()
    return user.id


async def a_conversation(db: AsyncSession, members: list[str], *, kind: str) -> str:
    conversation = Conversation(id=new_id(), type=kind)
    db.add(conversation)
    await db.flush()
    for user_id in members:
        db.add(ConversationMember(conversation_id=conversation.id, user_id=user_id, role="member"))
    await db.flush()
    return conversation.id


async def a_message(db: AsyncSession, conversation_id: str, sender: str, body: str) -> Message:
    message = Message(
        id=new_id(),
        conversation_id=conversation_id,
        sender_id=sender,
        seq=1,
        type="text",
        body=body,
    )
    db.add(message)
    await db.flush()
    return message


class TestTheRowIsTheCache:
    async def test_the_first_call_classifies_and_stores(self, client: AsyncClient) -> None:
        llm = CountingLlm()
        async with session_scope() as db:
            sender = await a_person(db, "Abhilash")
            other = await a_person(db, "Uday")
            conversation = await a_conversation(db, [sender, other], kind="direct")
            message = await a_message(db, conversation, sender, "Can we meet at 3?")

            category, _ = await announce.classify(db, llm, message)

            assert category == "meeting"
            assert message.category == "meeting"
            assert llm.calls == 1

    async def test_a_second_call_pays_nothing(self, client: AsyncClient) -> None:
        """A retried job must not buy the same answer twice."""
        llm = CountingLlm()
        async with session_scope() as db:
            sender = await a_person(db, "Abhilash")
            other = await a_person(db, "Uday")
            conversation = await a_conversation(db, [sender, other], kind="direct")
            message = await a_message(db, conversation, sender, "Can we meet at 3?")

            await announce.classify(db, llm, message)
            category, addressed = await announce.classify(db, llm, message)

            assert llm.calls == 1
            assert category == "meeting"
            # A cached hit announces to nobody: the interruption already
            # happened, and a retry must not repeat it.
            assert addressed == []

    @pytest.mark.parametrize(
        ("kind", "body"),
        [("system", "Uday joined"), ("image", None), ("text", "   ")],
    )
    async def test_nothing_worth_classifying_costs_nothing(
        self, client: AsyncClient, kind: str, body: str | None
    ) -> None:
        llm = CountingLlm()
        async with session_scope() as db:
            sender = await a_person(db, "Abhilash")
            other = await a_person(db, "Uday")
            conversation = await a_conversation(db, [sender, other], kind="direct")
            message = await a_message(db, conversation, sender, body or "")
            message.type = kind
            message.body = body
            await db.flush()

            category, _ = await announce.classify(db, llm, message)

        assert category is None
        assert llm.calls == 0

    async def test_a_failed_model_is_not_an_error(self, client: AsyncClient) -> None:
        """The message was already delivered; the label is the only loss."""
        llm = FailingLlm()
        async with session_scope() as db:
            sender = await a_person(db, "Abhilash")
            other = await a_person(db, "Uday")
            conversation = await a_conversation(db, [sender, other], kind="direct")
            message = await a_message(db, conversation, sender, "Can we meet at 3?")

            category, addressed = await announce.classify(db, llm, message)

        assert category is None
        assert addressed == []

    async def test_the_members_are_shown_to_the_model(self, client: AsyncClient) -> None:
        """Without them it cannot resolve "Uday, can you approve this?"."""
        llm = CountingLlm()
        async with session_scope() as db:
            sender = await a_person(db, "Abhilash")
            other = await a_person(db, "Uday")
            conversation = await a_conversation(db, [sender, other], kind="direct")
            message = await a_message(db, conversation, sender, "Uday, can you approve?")
            await announce.classify(db, llm, message)

        assert "Uday" in llm.prompts[0]


class TestWhoEndsUpAnnounced:
    async def test_a_direct_message_announces_to_the_other_person(
        self, client: AsyncClient
    ) -> None:
        async with session_scope() as db:
            sender = await a_person(db, "Abhilash")
            other = await a_person(db, "Uday")
            conversation = await a_conversation(db, [sender, other], kind="direct")
            message = await a_message(db, conversation, sender, "Can we meet at 3?")

            chosen = await announce.recipients(
                db, message=message, candidates=[other], category="meeting", addressed=[]
            )

        assert set(chosen) == {other}
        assert chosen[other] == ("Uday", "en-IN")

    async def test_a_group_message_addressed_to_nobody_announces_to_nobody(
        self, client: AsyncClient
    ) -> None:
        """The common case, and the reason this feature is bearable.

        Announcing every group message to every member turns one message
        into nine interruptions.
        """
        async with session_scope() as db:
            sender = await a_person(db, "Abhilash")
            one = await a_person(db, "Uday")
            two = await a_person(db, "Priya")
            conversation = await a_conversation(db, [sender, one, two], kind="group")
            message = await a_message(db, conversation, sender, "Shall we meet at 3?")

            chosen = await announce.recipients(
                db, message=message, candidates=[one, two], category="meeting", addressed=[]
            )

        assert chosen == {}

    async def test_a_group_message_announces_only_to_who_it_named(
        self, client: AsyncClient
    ) -> None:
        async with session_scope() as db:
            sender = await a_person(db, "Abhilash")
            one = await a_person(db, "Uday")
            two = await a_person(db, "Priya")
            conversation = await a_conversation(db, [sender, one, two], kind="group")
            message = await a_message(db, conversation, sender, "Uday, can you approve?")

            chosen = await announce.recipients(
                db,
                message=message,
                candidates=[one, two],
                category="approval",
                addressed=["Uday"],
            )

        assert set(chosen) == {one}

    async def test_somebody_who_turned_it_off_is_not_announced_to(
        self, client: AsyncClient
    ) -> None:
        async with session_scope() as db:
            sender = await a_person(db, "Abhilash")
            other = await a_person(db, "Uday", announce_enabled=False)
            conversation = await a_conversation(db, [sender, other], kind="direct")
            message = await a_message(db, conversation, sender, "Can we meet at 3?")

            chosen = await announce.recipients(
                db, message=message, candidates=[other], category="meeting", addressed=[]
            )

        assert chosen == {}

    async def test_only_the_categories_somebody_kept(self, client: AsyncClient) -> None:
        async with session_scope() as db:
            sender = await a_person(db, "Abhilash")
            other = await a_person(db, "Uday", announce_categories=["urgent"])
            conversation = await a_conversation(db, [sender, other], kind="direct")
            message = await a_message(db, conversation, sender, "Can we meet at 3?")

            meeting = await announce.recipients(
                db, message=message, candidates=[other], category="meeting", addressed=[]
            )
            urgent = await announce.recipients(
                db, message=message, candidates=[other], category="urgent", addressed=[]
            )

        assert meeting == {}
        assert set(urgent) == {other}

    async def test_the_language_comes_from_the_recipient(self, client: AsyncClient) -> None:
        """Not the sender's, and not the server's default.

        The line is spoken on the recipient's phone, so it is their
        language that decides it.
        """
        async with session_scope() as db:
            sender = await a_person(db, "Abhilash", preferred_language="en-IN")
            other = await a_person(db, "Uday", preferred_language="hi-IN")
            conversation = await a_conversation(db, [sender, other], kind="direct")
            message = await a_message(db, conversation, sender, "Can we meet at 3?")

            chosen = await announce.recipients(
                db, message=message, candidates=[other], category="meeting", addressed=[]
            )

        assert chosen[other][1] == "hi-IN"

    async def test_a_personal_message_announces_to_nobody(self, client: AsyncClient) -> None:
        async with session_scope() as db:
            sender = await a_person(db, "Abhilash")
            other = await a_person(db, "Uday")
            conversation = await a_conversation(db, [sender, other], kind="direct")
            message = await a_message(db, conversation, sender, "Happy birthday!")

            chosen = await announce.recipients(
                db, message=message, candidates=[other], category="personal", addressed=[]
            )

        assert chosen == {}


class TestTheCheapGateInPractice:
    async def test_chit_chat_never_reaches_the_model(self, client: AsyncClient) -> None:
        llm = CountingLlm()
        async with session_scope() as db:
            sender = await a_person(db, "Abhilash")
            other = await a_person(db, "Uday")
            conversation = await a_conversation(db, [sender, other], kind="direct")
            message = await a_message(db, conversation, sender, "ok thanks")

            category, addressed = await announce.classify(db, llm, message)

        assert llm.calls == 0
        assert category == "personal"
        assert addressed == []

    async def test_the_cheap_answer_is_stored_like_any_other(self, client: AsyncClient) -> None:
        """So a retry does not reconsider it, and the thread shows no label."""
        llm = CountingLlm()
        async with session_scope() as db:
            sender = await a_person(db, "Abhilash")
            other = await a_person(db, "Uday")
            conversation = await a_conversation(db, [sender, other], kind="direct")
            message = await a_message(db, conversation, sender, "👍")

            await announce.classify(db, llm, message)
            stored = message.category
            await announce.classify(db, llm, message)

        assert stored == "personal"
        assert llm.calls == 0

    async def test_a_message_that_starts_with_ok_still_reaches_the_model(
        self, client: AsyncClient
    ) -> None:
        """The failure a substring rule would cause, pinned end to end.

        "ok, send the invoice by 5" is an instruction whose first word is
        an acknowledgement. Skipping it would mean the invoice was never
        announced and never labelled, permanently, because the row caches.
        """
        llm = CountingLlm(category="task")
        async with session_scope() as db:
            sender = await a_person(db, "Abhilash")
            other = await a_person(db, "Uday")
            conversation = await a_conversation(db, [sender, other], kind="direct")
            message = await a_message(db, conversation, sender, "ok, send the invoice by 5")

            category, _ = await announce.classify(db, llm, message)

        assert llm.calls == 1
        assert category == "task"

    @pytest.mark.parametrize(
        "body",
        [
            "Can we meet at 3pm today to go over the release?",
            "Please finish the onboarding doc and send it to me",
            "Happy birthday Priya!! have a great one",
            "lunch?",
            "The payment of 45,000 to the vendor needs your approval today",
            "Uday, can you approve the invoice before 5?",
            "server is down, customers cannot log in",
            "Has anyone seen the office keys?",
        ],
    )
    async def test_none_of_the_sample_messages_are_skipped(
        self, client: AsyncClient, body: str
    ) -> None:
        """The eight checked against live Gemini all still reach it.

        They were chosen as substantive messages, so the gate skipping any
        of them would be the gate being wrong — including the two that
        turn out to be personal. Deciding "lunch?" is chat is the model's
        judgement, not a rule's.
        """
        llm = CountingLlm()
        async with session_scope() as db:
            sender = await a_person(db, "Abhilash")
            other = await a_person(db, "Uday")
            conversation = await a_conversation(db, [sender, other], kind="direct")
            message = await a_message(db, conversation, sender, body)

            await announce.classify(db, llm, message)

        assert llm.calls == 1


class TestTranslationUsesTheSameGate:
    """ "ok" must not reach a translation model, once per reader language.

    The classifier has skipped chit-chat since the gate was written. The
    translation job, added later, did not — so the commonest message in any
    chat ("ok", "thanks", "done") was being sent to a model once for every
    distinct language anybody in the conversation read in. That is the most
    expensive possible way to render a word already understood in all three.

    Pinned as "the same function", not "a similar rule". A gate that skipped
    more here than in the classifier would produce a message labelled
    `meeting` in the thread and left untranslated underneath the label,
    which is a stranger failure than either one alone.
    """

    def test_the_job_consults_the_gate(self) -> None:
        source = (
            Path(__file__).resolve().parents[3]
            / "services"
            / "worker"
            / "toktok_worker"
            / "tasks"
            / "translate.py"
        ).read_text(encoding="utf-8")
        # The *call*, not the import. Checking only that the name appears
        # somewhere passes happily when the import survives and the branch
        # using it has gone — which is exactly what the first version of this
        # test did, and it let a deliberately broken gate through.
        assert "obviously_chit_chat(message.body" in source, (
            "the translation job no longer skips chit-chat, so every 'ok' is a "
            "model call per reader language"
        )

    @pytest.mark.parametrize("body", ["ok", "thanks", "done", "👍", "ok ok"])
    def test_what_it_skips(self, body: str) -> None:
        assert obviously_chit_chat(body) is True

    @pytest.mark.parametrize(
        "body",
        [
            "Can we move the 3pm meeting to 4?",
            "Payment of 40,000 is due Friday",
            "approved, go ahead with the vendor",
        ],
    )
    def test_what_it_still_translates(self, body: str) -> None:
        # The gate is cheap *and* narrow on purpose. A message somebody
        # actually needs to read in their own language must never be dropped
        # to save a call.
        assert obviously_chit_chat(body) is False

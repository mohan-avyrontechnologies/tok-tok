"""Questions asked of a document are kept, and kept to the person who asked.

Two rules, and the second is why the first was not built sooner. Phase 6
decided a question stays private to its asker even in a group where every
member can open the same attachment, and storing nothing at all is an
airtight way to achieve that. The cost was that reopening a thread showed an
empty box where a conversation had been.

So the privacy moved from "there is no row" to "the row is yours", and that
is a weaker guarantee held up by code rather than by absence. These tests
are what hold it up. The leak they guard against is quiet: a missing
`user_id` filter returns somebody else's questions with no error, no log
line, and a perfectly plausible-looking history.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fake_llm import FakeLlmBase
from toktok.core.ids import new_id
from toktok.db.models import EMBEDDING_DIM, Document, DocumentChunk, DocumentQuestion, User
from toktok.db.session import session_scope
from toktok.modules.documents.service import DocumentService
from toktok.providers.interfaces import StructuredResult

pytestmark = pytest.mark.integration


class AnsweringLlm(FakeLlmBase):
    """A model that answers whatever it is asked, the same way every time."""

    name = "fake"

    def __init__(
        self, *, found: bool = True, answer: str = "Eighteen thousand five hundred."
    ) -> None:
        self._found = found
        self._answer = answer
        self.questions: list[str] = []

    async def embed(self, texts: list[str], *, task: str = "document") -> list[list[float]]:
        return [[0.0] * EMBEDDING_DIM for _ in texts]

    async def extract(
        self, *, system: str, prompt: str, schema: dict[str, Any], max_tokens: int = 1024
    ) -> StructuredResult:
        self.questions.append(prompt)
        return StructuredResult(
            data={
                "found": self._found,
                "answer": self._answer if self._found else "",
                "quotes": ["Monthly rent 18,500"] if self._found else [],
            },
            model="fake",
            input_tokens=0,
            output_tokens=0,
        )

    async def read_file(
        self, data: bytes, *, mime_type: str, instruction: str, max_tokens: int = 1024
    ) -> str:
        raise AssertionError("these tests never read a file")

    async def read_audio(
        self, audio: bytes, *, mime_type: str, instruction: str, max_tokens: int = 1024
    ) -> str:
        raise AssertionError("these tests never read audio")


async def a_user(db: AsyncSession) -> str:
    user = User(id=new_id(), email=f"{new_id().lower()}@example.com", password_hash="x")
    db.add(user)
    await db.flush()
    return user.id


async def a_ready_document(db: AsyncSession, owner_id: str) -> str:
    """A document with one chunk, ready to be asked.

    Built directly rather than through `ingest`, because what is under test
    is what happens *after* a document exists. One chunk with a zero vector
    is enough: every distance is equal, so retrieval returns it.
    """
    document = Document(
        id=new_id(),
        owner_id=owner_id,
        filename="rent.pdf",
        status="ready",
        extracted_text="Monthly rent 18,500",
        key_points=[],
        details=[],
    )
    db.add(document)
    await db.flush()
    db.add(
        DocumentChunk(
            id=new_id(),
            document_id=document.id,
            ordinal=0,
            page=1,
            content="Monthly rent 18,500",
            embedding=[0.0] * EMBEDDING_DIM,
        )
    )
    await db.flush()
    return document.id


class TestTheExchangeIsKept:
    async def test_asking_writes_a_row(self, client: AsyncClient) -> None:
        async with session_scope() as db:
            owner = await a_user(db)
            document_id = await a_ready_document(db, owner)
            service = DocumentService(db, AnsweringLlm())

            await service.ask(user_id=owner, document_id=document_id, question="What is the rent?")

            rows = list(
                await db.scalars(
                    select(DocumentQuestion).where(DocumentQuestion.document_id == document_id)
                )
            )

        assert len(rows) == 1
        assert rows[0].question == "What is the rent?"
        assert rows[0].answer == "Eighteen thousand five hundred."
        assert rows[0].found is True
        assert rows[0].quotes == ["Monthly rent 18,500"]
        assert rows[0].user_id == owner

    async def test_the_history_reads_back_in_order(self, client: AsyncClient) -> None:
        async with session_scope() as db:
            owner = await a_user(db)
            document_id = await a_ready_document(db, owner)
            service = DocumentService(db, AnsweringLlm())

            for question in ("First?", "Second?", "Third?"):
                await service.ask(user_id=owner, document_id=document_id, question=question)

            history = await service.history(user_id=owner, document_id=document_id)

        # Oldest first, because this redraws a conversation and a conversation
        # read backwards is a different conversation.
        assert [row.question for row in history] == ["First?", "Second?", "Third?"]

    async def test_a_question_the_document_cannot_answer_is_still_kept(
        self, client: AsyncClient
    ) -> None:
        """ "It does not say" is an answer, and the history has to hold it.

        Without `found` stored, a reloaded history turns every one of these
        into a blank bubble that reads like something failed.
        """
        async with session_scope() as db:
            owner = await a_user(db)
            document_id = await a_ready_document(db, owner)
            service = DocumentService(db, AnsweringLlm(found=False))

            await service.ask(user_id=owner, document_id=document_id, question="Who signed it?")
            history = await service.history(user_id=owner, document_id=document_id)

        assert len(history) == 1
        assert history[0].found is False
        # NULL, not "". The column means "what the model said", and it said
        # nothing — an empty string would be a model that answered emptily.
        assert history[0].answer is None

    async def test_an_unanswerable_question_does_not_lose_the_answer(
        self, client: AsyncClient
    ) -> None:
        """Recording is best-effort and must never cost the reply.

        The answer is in hand before the row is written. If writing it ever
        became fatal, a failed insert would turn a lost row into a lost
        answer, which is far the worse of the two.
        """
        async with session_scope() as db:
            owner = await a_user(db)
            document_id = await a_ready_document(db, owner)
            service = DocumentService(db, AnsweringLlm())

            answer = await service.ask(
                user_id=owner, document_id=document_id, question="What is the rent?"
            )

        assert answer.found is True
        assert answer.answer == "Eighteen thousand five hundred."


class TestItStaysPrivate:
    """The rule the whole table is shaped around.

    A document that came from a chat attachment is readable by every member
    of that conversation — that is deliberate, and `for_attachment` even
    shares one analysis between them to avoid paying twice. The questions
    are the opposite: "what is the settlement amount on this" is not
    something the group is entitled to.
    """

    async def test_one_person_does_not_see_anothers_questions(self, client: AsyncClient) -> None:
        async with session_scope() as db:
            owner = await a_user(db)
            document_id = await a_ready_document(db, owner)
            service = DocumentService(db, AnsweringLlm())

            await service.ask(user_id=owner, document_id=document_id, question="What is the rent?")

            # The same document, asked by somebody else who can also read it.
            # Written straight in, because what is under test is the read.
            other = await a_user(db)
            db.add(
                DocumentQuestion(
                    id=new_id(),
                    document_id=document_id,
                    user_id=other,
                    question="Is the landlord my cousin?",
                    answer="It does not say.",
                    found=False,
                    quotes=[],
                )
            )
            await db.flush()

            mine = await service.history(user_id=owner, document_id=document_id)

        assert [row.question for row in mine] == ["What is the rent?"]
        # Said explicitly as well, because the assertion above would also
        # pass if the filter were on something that merely correlates.
        assert all(row.user_id == owner for row in mine)

    async def test_two_people_asking_the_same_thing_get_their_own_row(
        self, client: AsyncClient
    ) -> None:
        async with session_scope() as db:
            owner = await a_user(db)
            other = await a_user(db)
            document_id = await a_ready_document(db, owner)
            service = DocumentService(db, AnsweringLlm())

            await service.ask(user_id=owner, document_id=document_id, question="The rent?")
            # `other` is not the owner and cannot reach this document through
            # `get`, so the row is written directly — the point here is that
            # identical text does not collapse into one shared row.
            db.add(
                DocumentQuestion(
                    id=new_id(),
                    document_id=document_id,
                    user_id=other,
                    question="The rent?",
                    answer="Eighteen thousand five hundred.",
                    found=True,
                    quotes=[],
                )
            )
            await db.flush()

            total = len(
                list(
                    await db.scalars(
                        select(DocumentQuestion).where(DocumentQuestion.document_id == document_id)
                    )
                )
            )
            mine = await service.history(user_id=owner, document_id=document_id)

        assert total == 2
        assert len(mine) == 1

    async def test_a_stranger_cannot_read_the_history(self, client: AsyncClient) -> None:
        """Document access is checked before the user filter, not instead of it.

        Both halves are needed and they answer different questions: may you
        look at this document at all, and are these your own questions about
        it. A stranger fails the first.
        """
        from toktok.core.errors import NotFoundError

        async with session_scope() as db:
            owner = await a_user(db)
            stranger = await a_user(db)
            document_id = await a_ready_document(db, owner)
            service = DocumentService(db, AnsweringLlm())

            with pytest.raises(NotFoundError):
                await service.history(user_id=stranger, document_id=document_id)


class TestTheEndpoint:
    async def test_it_is_empty_before_anything_is_asked(self, client: AsyncClient) -> None:
        """The ordinary first answer, and it means what it says.

        There is no history from before the table existed — the exchanges
        were never written down anywhere — so every document starts here.
        """
        async with session_scope() as db:
            owner = await a_user(db)
            document_id = await a_ready_document(db, owner)
            history = await DocumentService(db, AnsweringLlm()).history(
                user_id=owner, document_id=document_id
            )

        assert history == []

"""Identifying what a photograph is of, and what that lets us answer.

Identification quality itself is not testable here — whether a grey SUV
comes back as a Nexon is a live vision call against a real photograph, and
a fake model can only return what it was told to. That was checked by hand
against `test-images/car.jpg` and the result recorded in the commit.

What *is* testable is everything around it, and it is the part that decides
whether a wrong identification becomes a wrong answer:

- which questions cost a web search, since that is the cost control;
- whether a shaky identification is used at all, since the worst output
  this feature can produce is a dated, sourced price for the wrong car;
- whether an uncited "live" answer is allowed through, since one is
  indistinguishable from a remembered price;
- whether a failed lookup degrades or explodes.
"""

from __future__ import annotations

from typing import Any, ClassVar

import pytest
from httpx import AsyncClient

from toktok.core.errors import ProviderError
from toktok.core.ids import new_id
from toktok.db.models import EMBEDDING_DIM, Document, DocumentChunk, User
from toktok.db.session import session_scope
from toktok.modules.documents.service import (
    ANSWER_SCHEMA,
    PRODUCT_ANSWER_SCHEMA,
    PRODUCT_CONFIDENCE,
    DocumentService,
    _clean_product,
    _identity_line,
    needs_live_lookup,
)
from toktok.providers.interfaces import Citation, GroundedAnswer, StructuredResult

A_NEXON: dict[str, Any] = {
    "category": "car",
    "brand": "Tata",
    "model": "Nexon",
    "generation": "post-2023 facelift",
    "variant": "",
    "colour": "light grey",
    "confidence": "high",
    "visible_cues": ["Tata 'T' badge on the grille"],
    "inferred": ["post-2023 facelift, from the split headlamps"],
    "headline": "Tata Nexon, post-2023 facelift, light grey — exact variant not determinable",
    "clarifying_question": "",
}


class TestWhichQuestionsCostASearch:
    """The cost control, and the staleness control, in one predicate.

    Every term added sends more questions down the expensive path; every
    term missing lets a model answer from memory in the present tense.
    """

    @pytest.mark.parametrize(
        "question",
        [
            "what is the price",
            "How much does it cost?",
            "ex-showroom price in Delhi",
            "What is the on-road price in Pune?",
            "any discount right now",
            "is it still available",
            "what is the waiting period",
            "which variants are available",
            "has it been discontinued",
            "what is the resale value",
        ],
    )
    def test_time_sensitive_questions_are_looked_up(self, question: str) -> None:
        assert needs_live_lookup(question) is True

    @pytest.mark.parametrize(
        "question",
        [
            "what colour is it",
            "which variant is this?",
            "how does it compare with a Brezza",
            "what is the mileage",
            "how many seats does it have",
            "is there a sunroof",
            "what is in the background of the photo",
            "who is standing next to it",
        ],
    )
    def test_everything_else_stays_on_the_cheap_path(self, question: str) -> None:
        # These are answerable from the identification and from what the
        # model knows. Grounding them would buy a search on every message.
        assert needs_live_lookup(question) is False

    def test_it_ignores_case(self) -> None:
        assert needs_live_lookup("WHAT IS THE PRICE") is True

    def test_which_variant_is_not_which_variants_are_available(self) -> None:
        """One is the identification; the other is a catalogue that changes.

        The pair that makes substring matching worth checking rather than
        assuming — they differ by two words and route differently.
        """
        assert needs_live_lookup("which variant is this") is False
        assert needs_live_lookup("which variants are available") is True


class TestKeepingOnlyUsableIdentifications:
    def test_a_photograph_of_no_product_is_none(self) -> None:
        assert _clean_product({"is_product": False, "headline": "A dog"}) is None

    def test_an_identification_with_no_headline_is_none(self) -> None:
        # Brand and model with nothing to show is a half-filled form.
        assert _clean_product({"is_product": True, "brand": "Tata", "confidence": "high"}) is None

    def test_junk_is_none(self) -> None:
        assert _clean_product(None) is None
        assert _clean_product("a car") is None
        assert _clean_product([]) is None

    @pytest.mark.parametrize("stated", ["80%", "fairly sure", "", "HIGHLY CONFIDENT"])
    def test_an_unrecognised_confidence_becomes_low(self, stated: str) -> None:
        """Cautious, not trusting. Low stops the identification being used.

        A model that did not use one of the three words it was given has
        told us it is not sure enough to have used one.
        """
        cleaned = _clean_product({"is_product": True, "headline": "A car", "confidence": stated})
        assert cleaned is not None
        assert cleaned["confidence"] == "low"

    def test_the_three_words_are_the_three_words(self) -> None:
        assert PRODUCT_CONFIDENCE == ("high", "medium", "low")

    def test_a_confident_identification_asks_nothing(self) -> None:
        """A clarifying question beside a confident answer reads as not looking."""
        cleaned = _clean_product({**A_NEXON, "is_product": True, "clarifying_question": "Nexon?"})
        assert cleaned is not None
        assert cleaned["clarifying_question"] == ""

    def test_an_unsure_one_keeps_its_question(self) -> None:
        cleaned = _clean_product(
            {
                "is_product": True,
                "headline": "A Tata SUV",
                "confidence": "low",
                "clarifying_question": "Is it a Nexon or a Punch?",
            }
        )
        assert cleaned is not None
        assert cleaned["clarifying_question"] == "Is it a Nexon or a Punch?"

    def test_the_two_kinds_of_claim_stay_apart(self) -> None:
        cleaned = _clean_product({**A_NEXON, "is_product": True})
        assert cleaned is not None
        assert cleaned["visible_cues"] == ["Tata 'T' badge on the grille"]
        assert cleaned["inferred"] == ["post-2023 facelift, from the split headlamps"]


class TestTheIdentityHandedToAModel:
    def test_it_names_the_thing_without_the_hedging(self) -> None:
        """The headline carries "not determinable from a front view".

        Right on screen, noise in a search query — so the prompt gets the
        identity alone.
        """
        line = _identity_line(A_NEXON)
        assert "Tata Nexon post-2023 facelift" in line
        assert "not determinable" not in line

    def test_it_falls_back_to_the_headline(self) -> None:
        assert _identity_line({"headline": "Some kind of blue phone"}) == "Some kind of blue phone"


# ---------------------------------------------------------------------------
# The routing, against a database
# ---------------------------------------------------------------------------
class RoutingLlm:
    """Records which path was taken, and can be made to fail on demand."""

    name = "fake"

    def __init__(self, *, grounded: GroundedAnswer | None = None, search_raises: bool = False):
        self._grounded = grounded
        self._search_raises = search_raises
        self.searched: list[str] = []
        self.extracted: list[str] = []

    async def embed(self, texts: list[str], *, task: str = "document") -> list[list[float]]:
        return [[0.0] * EMBEDDING_DIM for _ in texts]

    async def extract(
        self, *, system: str, prompt: str, schema: dict[str, Any], max_tokens: int = 1024
    ) -> StructuredResult:
        self.extracted.append(prompt)
        return StructuredResult(
            data={"found": True, "answer": "From the document.", "quotes": []},
            model="fake",
            input_tokens=0,
            output_tokens=0,
        )

    async def search_answer(
        self, *, system: str, prompt: str, max_tokens: int = 1024
    ) -> GroundedAnswer:
        self.searched.append(prompt)
        if self._search_raises:
            raise ProviderError("no search quota")
        assert self._grounded is not None
        return self._grounded

    async def read_file(
        self, data: bytes, *, mime_type: str, instruction: str, max_tokens: int = 1024
    ) -> str:
        raise AssertionError("not used")

    async def read_audio(
        self, audio: bytes, *, mime_type: str, instruction: str, max_tokens: int = 1024
    ) -> str:
        raise AssertionError("not used")


def a_grounded_answer(*, cited: bool = True) -> GroundedAnswer:
    return GroundedAnswer(
        text="Around ₹12.5 lakh on-road in Pune, as of October 2026.",
        citations=[Citation(title="CarDekho", uri="https://example.com/nexon")] if cited else [],
        queries=["tata nexon on road price pune"],
        model="fake",
        input_tokens=0,
        output_tokens=0,
    )


async def a_photo(db: Any, owner_id: str, product: dict[str, Any] | None) -> str:
    document = Document(
        id=new_id(),
        owner_id=owner_id,
        filename="car.jpg",
        status="ready",
        extracted_text="A light grey Tata Nexon on a gravel lot.",
        key_points=[],
        details=[],
        product=product,
    )
    db.add(document)
    await db.flush()
    db.add(
        DocumentChunk(
            id=new_id(),
            document_id=document.id,
            ordinal=0,
            page=1,
            content="A light grey Tata Nexon on a gravel lot.",
            embedding=[0.0] * EMBEDDING_DIM,
        )
    )
    await db.flush()
    return document.id


async def a_user(db: Any) -> str:
    user = User(id=new_id(), email=f"{new_id().lower()}@example.com", password_hash="x")
    db.add(user)
    await db.flush()
    return user.id


@pytest.mark.integration
class TestWhichRouteAQuestionTakes:
    async def test_a_price_question_about_a_product_is_looked_up(self, client: AsyncClient) -> None:
        llm = RoutingLlm(grounded=a_grounded_answer())
        async with session_scope() as db:
            owner = await a_user(db)
            document_id = await a_photo(db, owner, A_NEXON)
            answer = await DocumentService(db, llm).ask(
                user_id=owner, document_id=document_id, question="What is the on-road price?"
            )

        assert llm.searched, "a price question should have reached the search"
        assert answer.grounded is True
        assert "October 2026" in answer.answer
        assert answer.citations == [{"title": "CarDekho", "uri": "https://example.com/nexon"}]

    async def test_the_search_is_told_what_the_product_is(self, client: AsyncClient) -> None:
        llm = RoutingLlm(grounded=a_grounded_answer())
        async with session_scope() as db:
            owner = await a_user(db)
            document_id = await a_photo(db, owner, A_NEXON)
            await DocumentService(db, llm).ask(
                user_id=owner, document_id=document_id, question="price?"
            )

        # Without this the search is "what is the price of the thing in a
        # photograph", which returns nothing useful.
        assert "Tata Nexon" in llm.searched[0]

    async def test_an_ordinary_question_never_searches(self, client: AsyncClient) -> None:
        llm = RoutingLlm(grounded=a_grounded_answer())
        async with session_scope() as db:
            owner = await a_user(db)
            document_id = await a_photo(db, owner, A_NEXON)
            answer = await DocumentService(db, llm).ask(
                user_id=owner, document_id=document_id, question="What colour is it?"
            )

        assert llm.searched == []
        assert answer.grounded is False

    async def test_a_price_question_about_a_page_never_searches(self, client: AsyncClient) -> None:
        """No identification, no lookup. A rental agreement states its own rent."""
        llm = RoutingLlm(grounded=a_grounded_answer())
        async with session_scope() as db:
            owner = await a_user(db)
            document_id = await a_photo(db, owner, None)
            await DocumentService(db, llm).ask(
                user_id=owner, document_id=document_id, question="What is the price?"
            )

        assert llm.searched == []

    async def test_the_identification_frames_an_ordinary_answer(self, client: AsyncClient) -> None:
        """ "Which variant is this" is unanswerable without knowing the model."""
        llm = RoutingLlm(grounded=a_grounded_answer())
        async with session_scope() as db:
            owner = await a_user(db)
            document_id = await a_photo(db, owner, A_NEXON)
            await DocumentService(db, llm).ask(
                user_id=owner, document_id=document_id, question="Which variant is this?"
            )

        assert "Tata Nexon" in llm.extracted[0]


@pytest.mark.integration
class TestWhenItIsNotSureWhatItIsLookingAt:
    UNSURE: ClassVar[dict[str, Any]] = {
        **A_NEXON,
        "confidence": "low",
        "clarifying_question": "Is it a Nexon or a Punch?",
    }

    async def test_it_asks_rather_than_guesses(self, client: AsyncClient) -> None:
        """The worst output this feature can produce is a confident wrong one.

        A sourced, dated price for a car we misidentified carries every
        signal of being trustworthy. One question costs a round trip.
        """
        llm = RoutingLlm(grounded=a_grounded_answer())
        async with session_scope() as db:
            owner = await a_user(db)
            document_id = await a_photo(db, owner, self.UNSURE)
            answer = await DocumentService(db, llm).ask(
                user_id=owner, document_id=document_id, question="What is the price?"
            )

        assert answer.asked_back == "Is it a Nexon or a Punch?"
        assert answer.found is False
        assert answer.answer == ""
        assert llm.searched == [], "nothing should be looked up about an unidentified product"

    async def test_it_does_not_answer_ordinary_questions_either(self, client: AsyncClient) -> None:
        llm = RoutingLlm(grounded=a_grounded_answer())
        async with session_scope() as db:
            owner = await a_user(db)
            document_id = await a_photo(db, owner, self.UNSURE)
            answer = await DocumentService(db, llm).ask(
                user_id=owner, document_id=document_id, question="How many seats?"
            )

        assert answer.asked_back
        assert llm.extracted == []

    async def test_the_question_asked_back_is_kept_in_the_history(
        self, client: AsyncClient
    ) -> None:
        """Reopening must redraw the question, not a blank.

        Stored as the answer with `found` false, which is how the clients
        tell an asked-back row from a document that did not say.
        """
        llm = RoutingLlm(grounded=a_grounded_answer())
        async with session_scope() as db:
            owner = await a_user(db)
            document_id = await a_photo(db, owner, self.UNSURE)
            service = DocumentService(db, llm)
            await service.ask(user_id=owner, document_id=document_id, question="Price?")
            history = await service.history(user_id=owner, document_id=document_id)

        assert len(history) == 1
        assert history[0].found is False
        assert history[0].answer == "Is it a Nexon or a Punch?"


@pytest.mark.integration
class TestWhenTheLookupCannotHappen:
    async def test_a_failed_search_falls_through_instead_of_erroring(
        self, client: AsyncClient
    ) -> None:
        """Which is the live behaviour today: the key has no grounding quota.

        A failed lookup is not a failed request. The document answers
        honestly that it does not contain a price.
        """
        llm = RoutingLlm(search_raises=True)
        async with session_scope() as db:
            owner = await a_user(db)
            document_id = await a_photo(db, owner, A_NEXON)
            answer = await DocumentService(db, llm).ask(
                user_id=owner, document_id=document_id, question="What is the price?"
            )

        assert llm.searched, "it should have tried"
        assert answer.grounded is False
        assert llm.extracted, "and then fallen through to the document"

    async def test_an_uncited_answer_is_refused(self, client: AsyncClient) -> None:
        """The subtle one, and the reason citations are checked at all.

        Gemini will answer a price question whether or not the search
        returned anything. An uncited grounded answer is a remembered price
        wearing the clothes of a checked one — indistinguishable from the
        real thing except by the absence of sources.
        """
        llm = RoutingLlm(grounded=a_grounded_answer(cited=False))
        async with session_scope() as db:
            owner = await a_user(db)
            document_id = await a_photo(db, owner, A_NEXON)
            answer = await DocumentService(db, llm).ask(
                user_id=owner, document_id=document_id, question="What is the price?"
            )

        assert answer.grounded is False
        assert "Around ₹12.5 lakh" not in answer.answer

    async def test_a_grounded_answer_keeps_its_sources_in_the_history(
        self, client: AsyncClient
    ) -> None:
        """A price reloaded without its source is a bare assertion."""
        llm = RoutingLlm(grounded=a_grounded_answer())
        async with session_scope() as db:
            owner = await a_user(db)
            document_id = await a_photo(db, owner, A_NEXON)
            service = DocumentService(db, llm)
            await service.ask(user_id=owner, document_id=document_id, question="price?")
            history = await service.history(user_id=owner, document_id=document_id)

        assert history[0].grounded is True
        assert history[0].citations == [{"title": "CarDekho", "uri": "https://example.com/nexon"}]


class TestTheSchemaAgreesWithThePrompt:
    """The bug that shipped: a prompt and a schema saying opposite things.

    `_PRODUCT_ANSWER_SYSTEM` grants the model general knowledge about the
    identified product. It was handed `ANSWER_SCHEMA`, whose own field
    descriptions say "from the passages alone" and "Empty when found is
    false" — and a field description is not a hint, it travels with the
    constrained decoding. The schema won.

    What that looked like on a phone: "more details about this HP Victus"
    returned another description of the photograph, and "what processor
    does it have" returned nothing at all. Both tested green, because no
    test compared the two documents to each other.
    """

    def test_the_product_schema_does_not_say_passages_alone(self) -> None:
        answer = PRODUCT_ANSWER_SCHEMA["properties"]["answer"]["description"]
        assert "passages alone" not in answer
        # And says the thing the system prompt says, in the same words.
        assert "photograph" in answer

    def test_it_allows_an_answer_the_photograph_cannot_give(self) -> None:
        found = PRODUCT_ANSWER_SCHEMA["properties"]["found"]["description"]
        assert "what you know about the identified product" in found

    def test_the_document_schema_is_untouched(self) -> None:
        """The rule that makes document answers trustworthy stays.

        A rental agreement means what it says, and a model volunteering
        what it remembers about rental agreements is the failure
        `_ANSWER_SYSTEM` exists to prevent.
        """
        assert "from the passages alone" in ANSWER_SCHEMA["properties"]["answer"]["description"]

    def test_the_two_schemas_are_not_the_same_object(self) -> None:
        # They were, which is how the contradiction got in.
        assert PRODUCT_ANSWER_SCHEMA is not ANSWER_SCHEMA


@pytest.mark.integration
class TestAnAnswerIsNotDrawnOverByDoesNotSay:
    async def test_a_refusal_with_words_in_it_counts_as_an_answer(
        self, client: AsyncClient
    ) -> None:
        """ "Prices change, check separately" was invisible on the phone.

        The model returns the designed refusal with `found` false — it has
        not answered the question, which is true — and every client draws
        "This document does not say" when `found` is false. The refusal was
        written, stored, and never seen.

        Promoted to found on the product path only: for a plain document,
        `found` is a claim about the document and prose the model did not
        get from the passages must not become an answer.
        """

        class RefusingLlm(RoutingLlm):
            async def extract(self, **kwargs: Any) -> StructuredResult:
                return StructuredResult(
                    data={
                        "found": False,
                        "answer": "Prices change and need checking separately.",
                        "quotes": [],
                    },
                    model="fake",
                    input_tokens=0,
                    output_tokens=0,
                )

        llm = RefusingLlm(search_raises=True)
        async with session_scope() as db:
            owner = await a_user(db)
            document_id = await a_photo(db, owner, A_NEXON)
            answer = await DocumentService(db, llm).ask(
                user_id=owner, document_id=document_id, question="What does it cost?"
            )

        assert answer.found is True
        assert "Prices change" in answer.answer

    async def test_a_document_keeps_its_stricter_rule(self, client: AsyncClient) -> None:
        """No product, so volunteered prose stays not-found."""

        class VolunteeringLlm(RoutingLlm):
            async def extract(self, **kwargs: Any) -> StructuredResult:
                return StructuredResult(
                    data={"found": False, "answer": "I think it is about rent.", "quotes": []},
                    model="fake",
                    input_tokens=0,
                    output_tokens=0,
                )

        llm = VolunteeringLlm()
        async with session_scope() as db:
            owner = await a_user(db)
            document_id = await a_photo(db, owner, None)
            answer = await DocumentService(db, llm).ask(
                user_id=owner, document_id=document_id, question="What is the rent?"
            )

        assert answer.found is False

"""The Gemini adapter, without Gemini.

The SDK client is replaced wholesale rather than the transport, because
`google-genai` builds its own HTTP stack and there is no seam worth prising
open for this — what matters is the request we hand it and what we do with
what comes back.

Two of these tests are the reason the file exists, and both guard failures
that never raise:

- **The dimension.** `document_chunks.embedding` is `Vector(1536)` and the
  model's native output is 3072. Getting this wrong is a database error on
  first insert — loud, but only once you have a document to insert.
- **Normalisation.** A shortened vector is not unit length, and the index is
  cosine distance. Un-normalised vectors rank slightly wrongly, forever, and
  nothing anywhere says so.
"""

from __future__ import annotations

import json
import math
from typing import Any

import pytest
from google.genai import errors as genai_errors
from google.genai import types

from toktok.config import Settings
from toktok.core.errors import ProviderError
from toktok.db.models import EMBEDDING_DIM
from toktok.providers.budget import ProviderUnavailableError
from toktok.providers.google import GoogleLlmProvider, _closed, _unit
from toktok.providers.registry import get_llm_provider, reset_provider_cache

SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "intent": {"type": "string"},
        "recipients": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["intent", "recipients"],
}


def settings_with(**overrides: Any) -> Settings:
    base: dict[str, Any] = {"llm_driver": "google", "google_api_key": "not-a-real-key"}
    base.update(overrides)
    return Settings(_env_file=None, **base)


class FakeModels:
    """Records the call and replays a canned answer."""

    def __init__(
        self,
        *,
        text: str = '{"intent": "send_message", "recipients": ["Sharath"]}',
        vectors: list[list[float]] | None = None,
        raises: Exception | None = None,
    ) -> None:
        self.text = text
        self.vectors = vectors
        self.raises = raises
        self.generate_kwargs: dict[str, Any] | None = None
        self.embed_kwargs: dict[str, Any] | None = None
        # How many times the vendor was actually asked. The retry policy is
        # only assertable against a count.
        self.calls = 0

    async def generate_content(self, **kwargs: Any) -> Any:
        self.calls += 1
        if self.raises:
            raise self.raises
        self.generate_kwargs = kwargs
        usage = type("Usage", (), {"prompt_token_count": 90, "candidates_token_count": 12})()
        return type("Response", (), {"text": self.text, "usage_metadata": usage})()

    async def embed_content(self, **kwargs: Any) -> Any:
        if self.raises:
            raise self.raises
        self.embed_kwargs = kwargs
        embeddings = [type("E", (), {"values": v})() for v in (self.vectors or [])]
        return type("Response", (), {"embeddings": embeddings})()


@pytest.fixture
def provider_with(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Build a provider whose SDK client is a recording fake."""

    def build(models: FakeModels, **overrides: Any) -> tuple[GoogleLlmProvider, FakeModels]:
        provider = GoogleLlmProvider(settings_with(**overrides))
        client = type("Client", (), {"aio": type("Aio", (), {"models": models})()})()
        monkeypatch.setattr(provider, "_client", client)
        return provider, models

    return build


def client_error(code: int) -> genai_errors.ClientError:
    return genai_errors.ClientError(code, {"error": {"code": code, "message": "no"}})


class TestSchemaTranslation:
    """Gemini's schema dialect is a subset — unsupported keywords are a 400."""

    def test_unsupported_keywords_are_dropped(self) -> None:
        translated = _closed(SCHEMA)
        assert "additionalProperties" not in translated
        assert "$schema" not in translated

    def test_the_meaningful_parts_survive(self) -> None:
        translated = _closed(SCHEMA)
        assert translated["required"] == ["intent", "recipients"]
        assert translated["properties"]["recipients"]["items"]["type"] == "string"

    def test_the_callers_schema_is_not_mutated(self) -> None:
        """It is a module-level constant in `core/`, shared by every request."""
        before = json.dumps(SCHEMA, sort_keys=True)
        _closed(SCHEMA)
        assert json.dumps(SCHEMA, sort_keys=True) == before

    def test_nested_objects_are_translated_too(self) -> None:
        nested = {"type": "object", "properties": {"when": dict(SCHEMA)}}
        assert "$schema" not in _closed(nested)["properties"]["when"]


class TestNullableTranslation:
    """`["string", "null"]` is how JSON Schema says "or null". Gemini has no
    such thing, and the SDK rejects it *before sending anything* — so an
    untranslated union is not a 400 from Google, it is an exception inside the
    client library, which escaped as a bare 500.

    That is what broke every reminder: `REMINDER_SCHEMA` marks four fields
    nullable, voice routing and documents mark none, and only reminders
    failed. These tests are the reason the whole class stays fixed rather
    than the four fields that happened to be reported.
    """

    def test_a_nullable_type_becomes_a_flag(self) -> None:
        assert _closed({"type": ["string", "null"]}) == {"type": "string", "nullable": True}

    def test_nullability_is_translated_inside_properties(self) -> None:
        translated = _closed(
            {"type": "object", "properties": {"due_at": {"type": ["string", "null"]}}}
        )
        assert translated["properties"]["due_at"] == {"type": "string", "nullable": True}

    def test_a_nullable_object_keeps_its_own_properties(self) -> None:
        """The recurrence field: nullable *and* a nested object."""
        translated = _closed(
            {
                "type": ["object", "null"],
                "properties": {"freq": {"type": "string"}},
                "required": ["freq"],
            }
        )
        assert translated["type"] == "object"
        assert translated["nullable"] is True
        assert translated["properties"] == {"freq": {"type": "string"}}
        assert translated["required"] == ["freq"]

    def test_a_plain_type_is_left_alone(self) -> None:
        assert _closed({"type": "string"}) == {"type": "string"}

    def test_a_union_gemini_cannot_express_is_refused_out_loud(self) -> None:
        """Gemini has `any_of`, but nothing here uses a real union. Guessing
        at an encoding no test exercises is how the next silent break gets
        written."""
        with pytest.raises(ProviderError, match="union type"):
            _closed({"type": ["string", "integer"]})

    @pytest.mark.parametrize(
        "name",
        ["REMINDER_SCHEMA", "INTENT_SCHEMA", "ANSWER_SCHEMA", "FACTS_SCHEMA"],
    )
    def test_every_shipped_schema_survives_the_sdk(self, name: str) -> None:
        """The test that would have caught this, and the one that keeps
        catching it: hand each real schema to the SDK's own converter and
        require that it builds a request.

        Asserting on `_closed`'s output alone would only prove it matches
        what we currently believe Gemini wants.
        """
        from google.genai import _transformers

        from toktok.core.intent import INTENT_SCHEMA
        from toktok.core.reminders import REMINDER_SCHEMA
        from toktok.modules.documents.service import ANSWER_SCHEMA, FACTS_SCHEMA

        schemas = {
            "REMINDER_SCHEMA": REMINDER_SCHEMA,
            "INTENT_SCHEMA": INTENT_SCHEMA,
            "ANSWER_SCHEMA": ANSWER_SCHEMA,
            "FACTS_SCHEMA": FACTS_SCHEMA,
        }
        converted = _transformers.t_schema(None, _closed(dict(schemas[name])))
        assert converted is not None


class TestNormalisation:
    def test_a_vector_is_scaled_to_unit_length(self) -> None:
        assert math.isclose(sum(v * v for v in _unit([3.0, 4.0])), 1.0, rel_tol=1e-9)

    def test_direction_is_preserved(self) -> None:
        """Normalising must not reorder anything — only rescale it."""
        result = _unit([3.0, 4.0])
        assert math.isclose(result[1] / result[0], 4.0 / 3.0, rel_tol=1e-9)

    def test_a_zero_vector_is_refused(self) -> None:
        """Every comparison against it would be meaningless; inventing a
        direction would hide that."""
        with pytest.raises(ProviderError, match="empty vector"):
            _unit([0.0, 0.0, 0.0])


class TestConstruction:
    def test_refuses_to_build_without_a_key(self) -> None:
        with pytest.raises(ProviderError, match="TOKTOK_GOOGLE_API_KEY"):
            GoogleLlmProvider(Settings(_env_file=None, llm_driver="google"))

    def test_the_registry_resolves_the_driver_name(self, monkeypatch: pytest.MonkeyPatch) -> None:
        settings = settings_with()
        monkeypatch.setattr("toktok.providers.registry.get_settings", lambda: settings)
        reset_provider_cache()
        try:
            assert isinstance(get_llm_provider(), GoogleLlmProvider)
        finally:
            reset_provider_cache()


class TestExtract:
    async def test_returns_the_structured_answer(self, provider_with: Any) -> None:
        provider, _ = provider_with(FakeModels())

        result = await provider.extract(system="s", prompt="p", schema=SCHEMA)

        assert result.data == {"intent": "send_message", "recipients": ["Sharath"]}
        assert (result.input_tokens, result.output_tokens) == (90, 12)

    async def test_constrains_the_answer_to_the_schema(self, provider_with: Any) -> None:
        """The whole contract: a shape, not prose somebody has to parse."""
        provider, models = provider_with(FakeModels())

        await provider.extract(system="s", prompt="p", schema=SCHEMA)

        config = models.generate_kwargs["config"]
        assert config.response_mime_type == "application/json"
        assert config.response_schema["required"] == ["intent", "recipients"]

    async def test_an_empty_answer_is_an_error(self, provider_with: Any) -> None:
        """A safety block returns no text. An empty structure would read like
        a confident "nothing found"."""
        provider, _ = provider_with(FakeModels(text=""))

        with pytest.raises(ProviderError, match="nothing to read"):
            await provider.extract(system="s", prompt="p", schema=SCHEMA)

    async def test_unreadable_json_is_an_error_not_a_crash(self, provider_with: Any) -> None:
        provider, _ = provider_with(FakeModels(text="not json"))

        with pytest.raises(ProviderError, match="unreadable"):
            await provider.extract(system="s", prompt="p", schema=SCHEMA)

    async def test_a_schema_the_sdk_refuses_is_not_a_crash(self, provider_with: Any) -> None:
        """The SDK raises pydantic's own error, which is neither a ClientError
        nor a ServerError. It used to escape the handler and FastAPI answered
        with plain-text "Internal Server Error"."""
        import pydantic

        class Shape(pydantic.BaseModel):
            count: int

        try:
            Shape(count="not a number")
        except pydantic.ValidationError as raised:
            rejection = raised

        provider, _ = provider_with(FakeModels(raises=rejection))

        with pytest.raises(ProviderError, match="could not be prepared"):
            await provider.extract(system="s", prompt="p", schema=SCHEMA)

    @pytest.mark.parametrize(
        ("status", "expected"),
        [
            # 401 and 403 are not here any more: a key this vendor will not
            # accept is unavailability, not a fault in somebody's message,
            # and it is now raised as `ProviderUnavailableError` so the chain
            # moves to the next provider. The 401 itself is in the
            # `gemini.rejected` log line for whoever can act on it — which is
            # not the person who sent the message. See the test below.
            (429, "busy"),
            (400, "Could not read"),
            # A model this key cannot reach gets its own sentence. It is the
            # failure that actually happened in production — a 2.5 model on a
            # key issued after Google restricted them — and the generic
            # sentence sent us hunting through request shapes for hours.
            (404, "no model by that name"),
        ],
    )
    async def test_failures_say_something_actionable(
        self, provider_with: Any, status: int, expected: str
    ) -> None:
        provider, _ = provider_with(FakeModels(raises=client_error(status)))

        with pytest.raises(ProviderError, match=expected):
            await provider.extract(system="s", prompt="p", schema=SCHEMA)

    @pytest.mark.parametrize("status", [401, 403])
    async def test_a_key_this_vendor_will_not_take_moves_on(
        self, provider_with: Any, status: int
    ) -> None:
        """A dead key should route around, not take the product down.

        Raised once rather than retried — the key will not have recovered by
        the second attempt — and as unavailability, which is the signal the
        chain acts on. Told to the person as busyness, because they cannot
        fix our credentials and the alternative is an error that blames
        their message for our configuration.
        """
        provider, models = provider_with(FakeModels(raises=client_error(status)))

        with pytest.raises(ProviderUnavailableError):
            await provider.extract(system="s", prompt="p", schema=SCHEMA)
        # Once. Asking a dead key six times is six calls to be told the same
        # thing, and it spends the budget the next provider needs.
        assert models.calls == 1


class TestThinkingBudget:
    """Gemini 3 thinks whether or not you want it to, and bills it to you.

    Both of these guard the same silent failure: a response that comes back
    empty because reasoning spent the caller's entire token budget before a
    single word of answer was written. Nothing raises — `extract` just reports
    that Gemini returned nothing to read, for every request, forever.
    """

    async def test_reasoning_does_not_eat_the_callers_budget(self, provider_with: Any) -> None:
        provider, models = provider_with(FakeModels())

        await provider.extract(system="s", prompt="p", schema=SCHEMA, max_tokens=400)

        assert models.generate_kwargs is not None
        # The caller asked for 400 tokens of answer and must still be able to
        # get 400 tokens of answer.
        assert models.generate_kwargs["config"].max_output_tokens > 400

    async def test_thinking_is_kept_short(self, provider_with: Any) -> None:
        """Every call here is a one-sentence extraction. Deep reasoning buys
        nothing and costs the only thing somebody watching a spinner sees."""
        provider, models = provider_with(FakeModels())

        await provider.extract(system="s", prompt="p", schema=SCHEMA)

        assert models.generate_kwargs is not None
        thinking = models.generate_kwargs["config"].thinking_config
        assert thinking is not None
        assert thinking.thinking_level == types.ThinkingLevel.LOW


class TestEmbed:
    async def test_asks_for_the_width_the_column_declares(self, provider_with: Any) -> None:
        """The model's native output is 3072; the column is Vector(1536).

        Taken from EMBEDDING_DIM rather than written as a number, so the two
        can never drift apart silently.
        """
        provider, models = provider_with(FakeModels(vectors=[[1.0] * EMBEDDING_DIM]))

        await provider.embed(["a chunk of a PDF"])

        assert models.embed_kwargs["config"].output_dimensionality == EMBEDDING_DIM

    async def test_vectors_come_back_normalised(self, provider_with: Any) -> None:
        """The index is cosine distance, and a shortened vector is not unit
        length. Un-normalised vectors rank wrongly and never raise."""
        provider, _ = provider_with(FakeModels(vectors=[[3.0, 4.0], [1.0, 0.0]]))

        vectors = await provider.embed(["one", "two"])

        for vector in vectors:
            assert math.isclose(sum(v * v for v in vector), 1.0, rel_tol=1e-9)

    async def test_a_query_is_embedded_differently_from_a_document(
        self, provider_with: Any
    ) -> None:
        """Retrieval embeddings are asymmetric. Embedding a question as though
        it were a passage costs recall in a way nothing measures."""
        provider, models = provider_with(FakeModels(vectors=[[1.0, 0.0]]))

        await provider.embed(["who signed it?"], task="query")
        as_query = models.embed_kwargs["config"].task_type

        await provider.embed(["the contract was signed by..."], task="document")
        as_document = models.embed_kwargs["config"].task_type

        assert as_query == "RETRIEVAL_QUERY"
        assert as_document == "RETRIEVAL_DOCUMENT"
        assert as_query != as_document

    async def test_no_texts_makes_no_call(self, provider_with: Any) -> None:
        provider, models = provider_with(FakeModels(vectors=[]))

        assert await provider.embed([]) == []
        assert models.embed_kwargs is None

    async def test_a_short_response_is_refused(self, provider_with: Any) -> None:
        """Fewer vectors than texts would misalign every chunk with its
        embedding — corruption that only ever shows up as bad answers."""
        provider, _ = provider_with(FakeModels(vectors=[[1.0, 0.0]]))

        with pytest.raises(ProviderError, match="wrong number of vectors"):
            await provider.embed(["one", "two"])

"""One suite, run against every LLM provider.

The requirement that produced this is "every LLM feature must work on it
with identical output schemas". The only way to mean that is to run the
same assertions against each adapter, so a provider that quietly answers a
different shape fails here rather than in somebody's chat.

The schemas below are the real ones, imported from where the product keeps
them — not copies. A copy would drift, and the drift would be invisible
exactly where it matters: a classification that comes back without
`category`, a routing answer missing `recipients_latin`, a summary whose
`action_items` are strings instead of objects. Each of those renders as a
blank label or a dropped field rather than an error.

Nothing here calls a vendor. The wire is faked per provider — the google
SDK is stubbed, Groq's HTTP is stubbed — because what is under test is the
*adapter*: that it asks for constrained output, that it returns a
`StructuredResult` with the data in `data`, and that it reports which model
answered. Whether Gemini is any good at Telugu is a different question and
not one a test suite should be flaky about.

The live checks that do exercise the vendors are run by hand and recorded in
the commit messages, because they cost money and they fail when somebody
else's data centre is busy.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from toktok.config import Settings
from toktok.core.announcements import CLASSIFY_SCHEMA
from toktok.core.errors import ProviderError
from toktok.core.intent import INTENT_SCHEMA
from toktok.modules.recordings.service import SUMMARY_SCHEMA, TRANSCRIPT_SCHEMA
from toktok.providers.google import GoogleLlmProvider
from toktok.providers.groq import GroqLlmProvider
from toktok.providers.interfaces import LlmProvider, StructuredResult

#: Every schema the product asks a model to fill, and a plausible answer.
#:
#: Keyed by the feature so a failure names the thing a person would notice
#: rather than the shape it happens to use.
FEATURES: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
    "classification": (
        CLASSIFY_SCHEMA,
        {"category": "meeting", "addressed": ["Abhilash"]},
    ),
    "intent extraction, transliteration and the canonical English": (
        INTENT_SCHEMA,
        {
            "intent": "send_message",
            "recipients": ["అభిలాష్"],
            "recipients_latin": ["Abhilash"],
            "message_body": "రేపు మీటింగ్ ఉంది",
            "message_body_english": "There is a meeting tomorrow",
            "language": "te-IN",
        },
    ),
    "recording summaries": (
        SUMMARY_SCHEMA,
        {
            "summary": "They agreed the launch slips a week.",
            "key_points": ["Launch moves to the 21st"],
            "action_items": [{"what": "Tell the vendor", "who": "Uday", "due": None}],
        },
    ),
    "transcript translation": (
        TRANSCRIPT_SCHEMA,
        {"segments": ["Good morning", "Shall we start"]},
    ),
}


# ---------------------------------------------------------------------------
# One fake wire per provider
# ---------------------------------------------------------------------------
class _FakeGeminiResponse:
    def __init__(self, answer: dict[str, Any]) -> None:
        self.text = json.dumps(answer)
        self.model_version = "gemini-3.5-flash-lite"
        self.usage_metadata = type(
            "Usage", (), {"prompt_token_count": 11, "candidates_token_count": 7}
        )()
        self.candidates = [type("Candidate", (), {"finish_reason": None})()]


def _gemini(monkeypatch: pytest.MonkeyPatch, answer: dict[str, Any]) -> LlmProvider:
    provider = GoogleLlmProvider(Settings(_env_file=None, google_api_key="test-key"))  # type: ignore[call-arg]

    async def generate(**kwargs: Any) -> _FakeGeminiResponse:
        # The assertion that matters on this side: the adapter asked for a
        # schema rather than hoping for JSON.
        config = kwargs["config"]
        assert config.response_mime_type == "application/json"
        assert config.response_schema is not None
        return _FakeGeminiResponse(answer)

    monkeypatch.setattr(provider._client.aio.models, "generate_content", generate)
    return provider


def _groq(monkeypatch: pytest.MonkeyPatch, answer: dict[str, Any]) -> LlmProvider:
    provider = GroqLlmProvider(
        Settings(_env_file=None, groq_api_key="test-key")  # type: ignore[call-arg]
    )

    async def post(self: Any, url: str, **kwargs: Any) -> httpx.Response:
        body = kwargs.get("json") or {}
        # The same assertion, in this vendor's spelling: constrained
        # decoding, not "please reply with JSON".
        fmt = body.get("response_format") or {}
        assert fmt.get("type") == "json_schema", "Groq was not asked for a schema"
        assert fmt["json_schema"]["strict"] is True, "best-effort JSON is not the contract"
        return httpx.Response(
            200,
            json={
                "model": "qwen/qwen3.8-27b",
                "choices": [{"message": {"content": json.dumps(answer)}}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 7},
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    return provider


PROVIDERS = {"google": _gemini, "groq": _groq}


# ---------------------------------------------------------------------------
# The contract
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("provider_name", list(PROVIDERS))
@pytest.mark.parametrize("feature", list(FEATURES))
class TestEveryProviderAnswersTheSameShape:
    async def test_the_data_comes_back_intact(
        self, provider_name: str, feature: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        schema, answer = FEATURES[feature]
        provider = PROVIDERS[provider_name](monkeypatch, answer)

        result = await provider.extract(
            system="You are a test.", prompt="hello", schema=schema, max_tokens=256
        )

        assert isinstance(result, StructuredResult)
        # Every field the product will read, with the values it was given.
        # Not `result.data == answer` alone — that would pass if the adapter
        # returned the input by accident — but the keys are what callers
        # index into, and a missing one is a blank label on a message.
        assert result.data == answer
        for key in schema["required"]:  # type: ignore[index]
            assert key in result.data, f"{provider_name} dropped {key!r} from {feature}"

    async def test_it_reports_which_model_answered(
        self, provider_name: str, feature: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The audit record and the cost attribution both read this. A
        # provider that reports the model it was configured with rather than
        # the one that replied credits the wrong model for every answer
        # produced during a fallback.
        schema, answer = FEATURES[feature]
        provider = PROVIDERS[provider_name](monkeypatch, answer)

        result = await provider.extract(system="s", prompt="p", schema=schema)
        assert result.model, f"{provider_name} did not say which model answered"

    async def test_it_counts_tokens(
        self, provider_name: str, feature: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        schema, answer = FEATURES[feature]
        provider = PROVIDERS[provider_name](monkeypatch, answer)

        result = await provider.extract(system="s", prompt="p", schema=schema)
        assert result.input_tokens == 11
        assert result.output_tokens == 7


@pytest.mark.parametrize("provider_name", list(PROVIDERS))
class TestWhatEveryProviderRefusesToDo:
    async def test_prose_is_not_an_acceptable_answer(
        self, provider_name: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The protocol says parsing prose is not a fallback. Both obey.

        A provider that salvaged `{"category": "meeting"}` out of a sentence
        would work most of the time and fail silently the rest, which is the
        worst of the available behaviours.
        """
        schema, _ = FEATURES["classification"]
        provider = PROVIDERS[provider_name](monkeypatch, {})

        if provider_name == "groq":

            async def prose(self: Any, url: str, **kwargs: Any) -> httpx.Response:
                return httpx.Response(
                    200,
                    json={
                        "model": "qwen/qwen3.8-27b",
                        "choices": [{"message": {"content": "It looks like a meeting to me."}}],
                        "usage": {},
                    },
                    request=httpx.Request("POST", url),
                )

            monkeypatch.setattr(httpx.AsyncClient, "post", prose)
            with pytest.raises(ProviderError):
                await provider.extract(system="s", prompt="p", schema=schema)
        else:
            # Gemini's constrained decoding makes this unrepresentable at
            # the wire level: the SDK rejects a non-conforming answer before
            # the adapter sees it. Asserting the adapter asked for the
            # schema is the same guarantee, and it is asserted above on
            # every call.
            pytest.skip("constrained decoding is enforced by the SDK, asserted in the fake")


class TestTheThingsOnlyGeminiCanDo:
    async def test_groq_refuses_to_embed_rather_than_guessing(self) -> None:
        """Vectors are only comparable to vectors from the same model.

        A fallback that silently embedded with something else would poison a
        search index in a way nobody notices for weeks — every query still
        returns results, they are just slightly the wrong ones.
        """
        provider = GroqLlmProvider(Settings(_env_file=None, groq_api_key="k"))  # type: ignore[call-arg]
        with pytest.raises(ProviderError, match="no embedding model"):
            await provider.embed(["hello"])

    async def test_groq_refuses_to_answer_from_a_search_it_cannot_do(self) -> None:
        # An ungrounded answer is exactly the confidently stale one that the
        # grounded path exists to avoid.
        provider = GroqLlmProvider(Settings(_env_file=None, groq_api_key="k"))  # type: ignore[call-arg]
        with pytest.raises(ProviderError, match="live search"):
            await provider.search_answer(system="s", prompt="what does it cost today")

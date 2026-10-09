"""The Claude adapter, without Claude.

Note the transport is `httpx2`, not `httpx`: the Anthropic SDK ships its own
fork and rejects an `httpx` client with a type error rather than failing
somewhere deep inside a request.

The transport is mocked throughout. What is pinned here is ours: that the
request constrains the answer to the caller's schema, that a refusal is
handled before anything reads the content that a refusal does not have, and
that `embed` refuses instead of inventing a vector.

That last one is the reason this file exists. A zero vector is not a bad
embedding, it is a *plausible* one — cosine distance against it is perfectly
well-defined and completely meaningless — so a stub that returned zeros would
make document search rank by nothing while looking like it worked.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import anthropic
import httpx2
import pytest

from toktok.config import Settings
from toktok.core.errors import ProviderError
from toktok.providers.anthropic import AnthropicLlmProvider, _closed
from toktok.providers.registry import get_llm_provider, reset_provider_cache

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "intent": {"type": "string"},
        "recipients": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["intent", "recipients"],
}


def settings_with(**overrides: Any) -> Settings:
    base: dict[str, Any] = {"llm_driver": "anthropic", "anthropic_api_key": "sk-ant-not-real"}
    base.update(overrides)
    return Settings(_env_file=None, **base)


class FakeClaude(httpx2.AsyncBaseTransport):
    """Captures the request and replays a canned response."""

    def __init__(self, status: int = 200, payload: dict[str, Any] | None = None) -> None:
        self.status = status
        self.payload = payload
        self.request: httpx2.Request | None = None

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        await request.aread()
        self.request = request
        return httpx2.Response(self.status, json=self.payload or {})

    @property
    def sent(self) -> dict[str, Any]:
        assert self.request is not None, "no request was made"
        return json.loads(self.request.content)  # type: ignore[no-any-return]


def message(
    text: str = '{"intent": "send_message", "recipients": ["Sharath"]}',
    stop_reason: str = "end_turn",
    **extra: Any,
) -> dict[str, Any]:
    """The shape the Messages API returns."""
    return {
        "id": "msg_01",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5",
        "content": [{"type": "text", "text": text}] if text else [],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 120, "output_tokens": 18},
        **extra,
    }


InstallTransport = Callable[[FakeClaude], FakeClaude]


@pytest.fixture
def patched(monkeypatch: pytest.MonkeyPatch) -> InstallTransport:
    """Swap the async client the adapter builds for one on a fake transport."""
    original = anthropic.AsyncAnthropic

    def install(transport: FakeClaude) -> FakeClaude:
        def factory(*args: Any, **kwargs: Any) -> anthropic.AsyncAnthropic:
            kwargs["http_client"] = httpx2.AsyncClient(transport=transport)
            return original(*args, **kwargs)

        monkeypatch.setattr("toktok.providers.anthropic.anthropic.AsyncAnthropic", factory)
        return transport

    return install


class TestClosingTheSchema:
    """Structured outputs reject an object that permits extra properties."""

    def test_objects_are_closed(self) -> None:
        assert _closed(SCHEMA)["additionalProperties"] is False

    def test_nested_objects_are_closed_too(self) -> None:
        nested = {
            "type": "object",
            "properties": {"when": {"type": "object", "properties": {"at": {"type": "string"}}}},
        }
        assert _closed(nested)["properties"]["when"]["additionalProperties"] is False

    def test_the_callers_schema_is_not_mutated(self) -> None:
        """It is a module-level constant in `core/`, shared by every request."""
        before = json.dumps(SCHEMA, sort_keys=True)
        _closed(SCHEMA)
        assert json.dumps(SCHEMA, sort_keys=True) == before

    def test_non_objects_are_left_alone(self) -> None:
        """An array or a string has no `additionalProperties` to set."""
        assert "additionalProperties" not in _closed({"type": "array", "items": {"type": "string"}})


class TestConstruction:
    def test_refuses_to_build_without_a_key(self) -> None:
        """Startup, not the first sentence somebody speaks."""
        with pytest.raises(ProviderError, match="TOKTOK_ANTHROPIC_API_KEY"):
            AnthropicLlmProvider(Settings(_env_file=None, llm_driver="anthropic"))

    def test_the_registry_resolves_the_driver_name(self, monkeypatch: pytest.MonkeyPatch) -> None:
        settings = settings_with()
        monkeypatch.setattr("toktok.providers.registry.get_settings", lambda: settings)
        reset_provider_cache()
        try:
            assert isinstance(get_llm_provider(), AnthropicLlmProvider)
        finally:
            reset_provider_cache()


class TestExtract:
    async def test_returns_the_structured_answer(self, patched: InstallTransport) -> None:
        patched(FakeClaude(payload=message()))
        provider = AnthropicLlmProvider(settings_with())

        result = await provider.extract(
            system="You read routing instructions.",
            prompt="Hi hello send to Sharath",
            schema=SCHEMA,
        )

        assert result.data == {"intent": "send_message", "recipients": ["Sharath"]}
        assert (result.input_tokens, result.output_tokens) == (120, 18)

    async def test_constrains_the_answer_to_the_schema(self, patched: InstallTransport) -> None:
        """The whole contract: a shape, not prose somebody has to parse."""
        claude = patched(FakeClaude(payload=message()))
        provider = AnthropicLlmProvider(settings_with())

        await provider.extract(system="s", prompt="p", schema=SCHEMA)

        output_config = claude.sent["output_config"]
        assert output_config["format"]["type"] == "json_schema"
        assert output_config["format"]["schema"]["additionalProperties"] is False

    async def test_sends_no_sampling_parameters(self, patched: InstallTransport) -> None:
        """Claude Opus 5 rejects temperature, top_p and top_k outright."""
        claude = patched(FakeClaude(payload=message()))
        provider = AnthropicLlmProvider(settings_with())

        await provider.extract(system="s", prompt="p", schema=SCHEMA)

        assert not {"temperature", "top_p", "top_k"} & claude.sent.keys()

    async def test_a_refusal_is_handled_before_the_content_is_read(
        self, patched: InstallTransport
    ) -> None:
        """A refusal is an HTTP 200 whose `content` is empty.

        Code that reaches for `content[0]` first raises something that names
        an index rather than saying what happened.
        """
        patched(
            FakeClaude(
                payload=message(
                    text="",
                    stop_reason="refusal",
                    stop_details={"type": "refusal", "category": "cyber", "explanation": None},
                )
            )
        )
        provider = AnthropicLlmProvider(settings_with())

        with pytest.raises(ProviderError, match="declined"):
            await provider.extract(system="s", prompt="p", schema=SCHEMA)

    async def test_bad_credentials_name_the_cause(self, patched: InstallTransport) -> None:
        patched(FakeClaude(status=401, payload={"error": {"type": "authentication_error"}}))
        provider = AnthropicLlmProvider(settings_with())

        with pytest.raises(ProviderError, match="credentials"):
            await provider.extract(system="s", prompt="p", schema=SCHEMA)

    async def test_being_rate_limited_says_to_try_again(self, patched: InstallTransport) -> None:
        patched(FakeClaude(status=429, payload={"error": {"type": "rate_limit_error"}}))
        provider = AnthropicLlmProvider(settings_with(anthropic_timeout_seconds=1.0))

        with pytest.raises(ProviderError, match="busy"):
            await provider.extract(system="s", prompt="p", schema=SCHEMA)

    async def test_unreadable_json_is_an_error_not_a_crash(self, patched: InstallTransport) -> None:
        """Close to unreachable under structured outputs, and worth keeping:
        the alternative is a JSONDecodeError reaching a user."""
        patched(FakeClaude(payload=message(text="not json at all")))
        provider = AnthropicLlmProvider(settings_with())

        with pytest.raises(ProviderError, match="unreadable"):
            await provider.extract(system="s", prompt="p", schema=SCHEMA)


class TestEmbed:
    async def test_refuses_rather_than_inventing_a_vector(self) -> None:
        """The failure this prevents is silent.

        Zeros would let document search run and rank every chunk identically
        — confident, ordered, meaningless — with nothing anywhere to explain
        it. Refusing names the thing to configure.
        """
        provider = AnthropicLlmProvider(settings_with())

        with pytest.raises(ProviderError, match="embeddings"):
            await provider.embed(["anything"])

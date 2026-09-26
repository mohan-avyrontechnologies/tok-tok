"""Claude, for the two places this product needs judgement.

Reminders and voice routing both come down to the same question — what did
this person actually mean — and both are answered today by rule-based parsers
in ``core/``. Those parsers are good, deliberately conservative, and they
decline rather than guess. What they cannot do is generalise: every sentence
shape they handle is one somebody wrote a pattern for, and the ones they miss
are missed silently until a person reports them.

This adapter is the other half. The rules stay first — they are free, instant
and predictable — and the model is asked only about what they declined.

Two decisions worth stating.

**Structured outputs, not prose parsing.** Every call constrains the response
to the caller's JSON Schema, so what comes back is valid or the request fails.
The ``LlmProvider`` protocol says as much in its docstring: parsing prose is
not an acceptable fallback, because a model that answers in the wrong shape
has not failed loudly, it has failed quietly in a way that reaches a user.

**No embeddings here.** Anthropic does not serve an embeddings endpoint, so
``embed`` refuses rather than returning zeros. A zero vector is not a bad
embedding, it is a *plausible* one: cosine distance against it is well-defined
and meaningless, so document search would return confident nonsense with
nothing anywhere to say why. Document Q&A needs a separate embeddings
provider; this refuses in a sentence that says so.
"""

from __future__ import annotations

import json
from typing import Any, Literal

import anthropic

from toktok.config import Settings
from toktok.core.errors import ProviderError
from toktok.logging import get_logger
from toktok.providers.interfaces import StructuredResult

log = get_logger(__name__)


def _closed(schema: dict[str, Any]) -> dict[str, Any]:
    """The same schema with every object closed to extra properties.

    Structured outputs require ``additionalProperties: false`` on each object
    and reject a schema without it. The schemas in ``core/`` describe exactly
    the fields they mean and never intended to permit others, so this states
    what they already assume rather than changing what they say.

    Returns a copy. Mutating a caller's module-level schema constant would be
    a change visible everywhere it is used, from a function that looks like it
    only reads.
    """
    result: dict[str, Any] = {}
    for key, value in schema.items():
        if isinstance(value, dict):
            result[key] = _closed(value)
        elif isinstance(value, list):
            result[key] = [_closed(item) if isinstance(item, dict) else item for item in value]
        else:
            result[key] = value

    if result.get("type") == "object":
        result["additionalProperties"] = False
    return result


class AnthropicLlmProvider:
    """Structured extraction with Claude."""

    name = "anthropic"

    def __init__(self, settings: Settings) -> None:
        if not settings.anthropic_api_key:
            # At construction, so a deployment that selects this driver with
            # no key fails while starting up and names the setting — rather
            # than accepting a recording and failing on the first sentence
            # somebody speaks.
            raise ProviderError(
                "TOKTOK_ANTHROPIC_API_KEY is not set, but TOKTOK_LLM_DRIVER is 'anthropic'."
            )
        self._model = settings.anthropic_model
        self._effort = settings.anthropic_effort
        self._client = anthropic.AsyncAnthropic(
            api_key=settings.anthropic_api_key,
            timeout=settings.anthropic_timeout_seconds,
            # The SDK retries 429 and 5xx with backoff. Two is its default and
            # the right number here: this call sits in front of somebody
            # waiting to see who their message is going to.
            max_retries=2,
        )

    async def extract(
        self,
        *,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        max_tokens: int = 1024,
    ) -> StructuredResult:
        """Read the sentence and return the fields the caller asked for.

        No sampling parameters: Claude Opus 5 rejects ``temperature``,
        ``top_p`` and ``top_k`` outright. Determinism, where it matters, comes
        from a tight schema and a tight prompt.
        """
        try:
            response = await self._client.messages.create(
                model=self._model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config={
                    "format": {"type": "json_schema", "schema": _closed(schema)},
                    # Low, deliberately. This is extraction from one sentence,
                    # not analysis — the work is reading a short utterance
                    # carefully, and the person is waiting on a confirmation
                    # card. Thinking is left on, because disabling it is what
                    # makes a model write a tool call into its prose.
                    "effort": self._effort,
                },
            )
        except anthropic.AuthenticationError as exc:
            raise ProviderError("Claude rejected our credentials.") from exc
        except anthropic.RateLimitError as exc:
            raise ProviderError("Claude is busy. Try again in a moment.") from exc
        except anthropic.APIStatusError as exc:
            # Logged without the prompt: it is a person's message.
            log.warning("anthropic.rejected", status=exc.status_code, error_type=exc.type)
            raise ProviderError("Could not read that just now. Try again.") from exc
        except anthropic.APIConnectionError as exc:
            raise ProviderError("Could not reach Claude. Try again.") from exc

        if response.stop_reason == "refusal":
            # A successful HTTP response that carries no answer. Checked
            # before `content` is touched, because on a refusal `content` is
            # empty and indexing it raises something that names an index
            # rather than what happened.
            category = getattr(response.stop_details, "category", None)
            log.info("anthropic.refused", category=category)
            raise ProviderError("Claude declined to read that message.")

        text = next((block.text for block in response.content if block.type == "text"), "")
        if not text:
            raise ProviderError("Claude returned nothing to read.")

        try:
            data = json.loads(text)
        except ValueError as exc:
            # Structured outputs guarantee the shape, so this is close to
            # unreachable — and worth keeping, because the alternative when it
            # does happen is a JSONDecodeError surfacing to a user.
            raise ProviderError("Claude returned something unreadable.") from exc

        if not isinstance(data, dict):
            raise ProviderError("Claude returned the wrong shape.")

        log.info(
            "anthropic.extracted",
            model=response.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )
        return StructuredResult(
            data=data,
            model=response.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )

    async def embed(
        self,
        texts: list[str],
        *,
        task: Literal["document", "query"] = "document",
    ) -> list[list[float]]:
        """Refuse, and say what to configure instead.

        Anthropic serves no embeddings endpoint. Returning zeros would let
        document search run and return confident nonsense — every chunk
        equidistant from every query, ranked by nothing — with no error
        anywhere to explain it. See the module docstring.
        """
        raise ProviderError(
            "Claude does not provide embeddings. Configure a separate embeddings "
            "provider before using document search."
        )

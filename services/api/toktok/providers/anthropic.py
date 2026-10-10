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

import base64
import json
from typing import Any, Literal

import anthropic
from anthropic.types import Base64ImageSourceParam, ImageBlockParam, TextBlockParam

from toktok.config import Settings
from toktok.core.errors import ProviderError
from toktok.logging import get_logger
from toktok.providers.interfaces import GroundedAnswer, StructuredResult

log = get_logger(__name__)

# Claude takes exactly these four. Spelled out rather than passed through,
# because the value has to narrow to the SDK's Literal — and because an
# unsupported format is worth refusing by name rather than as a 400.
_CLAUDE_IMAGE_TYPES: dict[str, Literal["image/jpeg", "image/png", "image/gif", "image/webp"]] = {
    "image/jpeg": "image/jpeg",
    "image/png": "image/png",
    "image/gif": "image/gif",
    "image/webp": "image/webp",
}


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

    async def search_answer(
        self,
        *,
        system: str,
        prompt: str,
        max_tokens: int = 1024,
    ) -> GroundedAnswer:
        """Refused: this adapter has no search tool wired to it.

        Raising is the required behaviour, not a gap left open. The one
        thing a grounded lookup must never do is answer from the model's
        own weights — a price recalled from training data is stated with
        the same confidence as one read off a dealer page this morning, and
        the caller has no way to tell them apart. Declining lets the caller
        say it could not check, which is true and useful.
        """
        raise ProviderError(
            "Live lookups are not available on this provider. "
            "Set TOKTOK_LLM_DRIVER=google for questions that need current information."
        )

    async def read_file(
        self,
        data: bytes,
        *,
        mime_type: str,
        instruction: str,
        max_tokens: int = 1024,
    ) -> str:
        """Look at the data and answer in prose.

        Implemented rather than refused — unlike ``embed``. Claude can see,
        so declining would be a false statement about the model dressed up
        as a limitation, and it would make the driver silently worse than
        the one beside it.

        Base64 inline rather than the Files API, for the same reason as the
        Gemini adapter: what arrives here is capped by the media rules well
        below the inline limit, and an upload-then-reference round trip
        doubles the wait on something a person is watching.
        """
        if mime_type not in _CLAUDE_IMAGE_TYPES:
            # Refused here rather than sent and rejected: the API answers a
            # 400 that names a field, and the person who uploaded a TIFF
            # deserves to be told it was the format.
            raise ProviderError(
                f"Claude cannot read {mime_type} images. "
                f"Supported: {', '.join(sorted(_CLAUDE_IMAGE_TYPES))}."
            )

        try:
            response = await self._client.messages.create(
                model=self._model,
                max_tokens=max_tokens,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            ImageBlockParam(
                                type="image",
                                source=Base64ImageSourceParam(
                                    type="base64",
                                    media_type=_CLAUDE_IMAGE_TYPES[mime_type],
                                    data=base64.b64encode(data).decode("ascii"),
                                ),
                            ),
                            TextBlockParam(type="text", text=instruction),
                        ],
                    }
                ],
            )
        except anthropic.AuthenticationError as exc:
            raise ProviderError("Claude rejected our credentials.") from exc
        except anthropic.RateLimitError as exc:
            raise ProviderError("Claude is busy. Try again in a moment.") from exc
        except anthropic.APIStatusError as exc:
            log.warning("anthropic.image_rejected", status=exc.status_code, error_type=exc.type)
            raise ProviderError("Could not read that data just now. Try again.") from exc
        except anthropic.APIConnectionError as exc:
            raise ProviderError("Could not reach Claude. Try again.") from exc

        if response.stop_reason == "refusal":
            # Before `content` is touched: on a refusal it is empty, and
            # indexing it raises something that names an index rather than
            # what happened.
            log.info("anthropic.image_refused")
            raise ProviderError("Claude declined to describe that data.")

        text = next((block.text for block in response.content if block.type == "text"), "")
        if not text:
            # Empty is not an answer. Indexed, it would make the picture look
            # like a blank page and nothing later could tell the difference.
            raise ProviderError("Claude returned nothing about that data.")
        return text

    async def read_audio(
        self,
        audio: bytes,
        *,
        mime_type: str,
        instruction: str,
        max_tokens: int = 8192,
    ) -> str:
        """Refuse, and say what to configure instead.

        Claude takes images and not audio. This is the ``embed`` case rather
        than the ``read_file`` one: declining a thing the model genuinely
        cannot do is honest, and declining one it can is a false statement
        about the model dressed up as a limitation.
        """
        raise ProviderError(
            "Claude cannot transcribe audio. Set TOKTOK_LLM_DRIVER=google, "
            "which can, or configure a dedicated speech provider."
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

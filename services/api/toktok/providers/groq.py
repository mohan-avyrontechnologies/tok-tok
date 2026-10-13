"""Groq: the free end of the chain, for when Gemini is busy.

Added after an outage that took every AI feature in the product down at
once. ``gemini-3.5-flash-lite`` returned 503 "experiencing high demand" on
four attempts in five; ``gemini-3.5-flash`` answered every time — until it
did not, and then both were degraded together. A per-model fallback within
one vendor only helps while that vendor has a healthy model, so this is the
second vendor.

## The model, and why there is only one choice

``qwen/qwen3.8-27b``. The requirement is a model that does **both** vision
and schema-constrained JSON, and on Groq's documented lineup exactly one
does: structured outputs with ``strict: true`` are listed for the
``gpt-oss`` models and this one, and vision is documented for this one
alone. "Cheapest that supports vision and structured output" therefore has
a single candidate rather than a shortlist — which is worth saying plainly,
because it reads like a considered trade-off and is not one.

Configurable through ``TOKTOK_GROQ_MODEL`` so that when Groq's lineup moves
— and it moves often — this is a dashboard change rather than a deploy.

## What this provider does not do

``embed`` and ``search_answer`` raise. Groq hosts no embedding model and has
no grounded search, and the honest failure is to say so: an embedding
provider that silently returned vectors from a different model would poison
a search index in a way nobody would notice for weeks, and a "grounded"
answer with no grounding is exactly the stale confident answer that the
grounded path exists to avoid.

The chain knows this and keeps both on Gemini rather than asking.

## Transcription is degraded, deliberately

``read_audio`` uses ``whisper-large-v3``, which transcribes well and does
not diarise. Gemini's answer labels speakers; this one cannot, so the
transcript comes back as timestamped turns attributed to one speaker. That
is a real loss and it is still better than a recording that fails: the
summary, the key points and the action items are all built by a second
``extract`` call over the text, and those are unaffected.
"""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx

from toktok.config import Settings
from toktok.core.errors import ProviderError
from toktok.logging import get_logger
from toktok.providers import budget
from toktok.providers.interfaces import GroundedAnswer, StructuredResult

log = get_logger(__name__)

#: Groq speaks the OpenAI wire format, which is why there is no vendor SDK
#: here — one `httpx` client and two endpoints is the whole integration.
BASE_URL = "https://api.groq.com/openai/v1"

#: Transcription. A separate model from the chat one, as it is everywhere.
WHISPER_MODEL = "whisper-large-v3"


def _retryable(exc: BaseException) -> bool:
    """Whether asking Groq again could plausibly work.

    The same policy as the Gemini adapter, for the same reasons: 5xx and 429
    are about timing, 401 and 403 mean this vendor cannot serve a request
    that is otherwise fine — and since this is the last link in the chain, a
    dead key here should still be reported as unavailability rather than as
    a fault in somebody's message.
    """
    if isinstance(exc, httpx.HTTPError) and not isinstance(exc, httpx.HTTPStatusError):
        # Transport: timeouts, resets, DNS. Nothing about the request.
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code >= 500 or exc.response.status_code in (401, 403, 429)
    return False


class GroqLlmProvider:
    """Structured extraction, vision and transcription, via Groq."""

    name = "groq"

    def __init__(self, settings: Settings) -> None:
        if not settings.groq_api_key:
            raise ProviderError("TOKTOK_GROQ_API_KEY is not set, but Groq is in the LLM chain.")
        self._key = settings.groq_api_key
        self._model = settings.groq_model
        self._timeout = settings.groq_timeout_seconds

    # -- the wire ----------------------------------------------------------
    async def _post(self, path: str, **kwargs: Any) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.post(
                f"{BASE_URL}{path}",
                headers={"Authorization": f"Bearer {self._key}"},
                **kwargs,
            )
            response.raise_for_status()
            return dict(response.json())

    async def _chat(self, model: str, body: dict[str, Any]) -> dict[str, Any]:
        return await self._post("/chat/completions", json={**body, "model": model})

    @staticmethod
    def _schema_format(schema: dict[str, Any]) -> dict[str, Any]:
        """Groq's spelling of "the answer is this shape or the call fails".

        `strict` is the point. Without it this is best-effort and the
        contract the `LlmProvider` protocol states — that parsing prose is
        not an acceptable fallback — would quietly stop holding on this
        provider while continuing to hold on the other one.
        """
        return {
            "type": "json_schema",
            "json_schema": {"name": "answer", "schema": schema, "strict": True},
        }

    @staticmethod
    def _content(payload: dict[str, Any]) -> str:
        choices = payload.get("choices") or []
        if not choices:
            raise ProviderError("Groq returned nothing to read.")
        message = choices[0].get("message") or {}
        return str(message.get("content") or "")

    @staticmethod
    def _usage(payload: dict[str, Any]) -> tuple[int, int]:
        usage = payload.get("usage") or {}
        return int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)

    # -- the protocol ------------------------------------------------------
    async def extract(
        self,
        *,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        max_tokens: int = 1024,
    ) -> StructuredResult:
        async def call(model: str) -> dict[str, Any]:
            return await self._chat(
                model,
                {
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": prompt},
                    ],
                    "response_format": self._schema_format(schema),
                    "max_completion_tokens": max_tokens,
                },
            )

        payload = await budget.attempt(
            call, models=[self._model], retryable=_retryable, provider=self.name
        )
        raw = self._content(payload)
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise ProviderError("Groq returned something unreadable.") from exc
        if not isinstance(data, dict):
            raise ProviderError("Groq returned the wrong shape.")

        inputs, outputs = self._usage(payload)
        return StructuredResult(
            data=data,
            # The model that answered, which is what the audit record wants.
            model=str(payload.get("model") or self._model),
            input_tokens=inputs,
            output_tokens=outputs,
        )

    async def read_file(
        self,
        data: bytes,
        *,
        mime_type: str,
        instruction: str,
        max_tokens: int = 1024,
    ) -> str:
        if not mime_type.startswith("image/"):
            # Gemini reads PDFs directly; Groq's vision endpoint takes
            # images only. Saying so is better than sending a PDF as an
            # image and getting a confident description of nothing.
            raise ProviderError(f"Groq cannot read {mime_type}.")

        encoded = base64.b64encode(data).decode("ascii")

        async def call(model: str) -> dict[str, Any]:
            return await self._chat(
                model,
                {
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": instruction},
                                {
                                    "type": "image_url",
                                    "image_url": {"url": f"data:{mime_type};base64,{encoded}"},
                                },
                            ],
                        }
                    ],
                    "max_completion_tokens": max_tokens,
                },
            )

        payload = await budget.attempt(
            call, models=[self._model], retryable=_retryable, provider=self.name
        )
        return self._content(payload)

    async def read_audio(
        self,
        audio: bytes,
        *,
        mime_type: str,
        instruction: str,
        max_tokens: int = 8192,
    ) -> str:
        """Transcribe with Whisper. Timestamps yes, speakers no.

        `instruction` is accepted and unused: Whisper transcribes and does
        not take direction. Dropping it from the signature is not an option
        — it is the protocol — and pretending to honour it would be worse
        than saying here that it is ignored.
        """

        async def call(model: str) -> dict[str, Any]:
            return await self._post(
                "/audio/transcriptions",
                files={"file": ("recording", audio, mime_type or "audio/mpeg")},
                data={"model": model, "response_format": "verbose_json"},
            )

        payload = await budget.attempt(
            call, models=[WHISPER_MODEL], retryable=_retryable, provider=self.name
        )

        segments = payload.get("segments")
        if not isinstance(segments, list) or not segments:
            return str(payload.get("text") or "")

        # The shape `recordings._split_segments` reads: a timestamp, a
        # speaker, then the words. One speaker throughout, because that is
        # the truth — inventing turn boundaries Whisper did not report would
        # attribute sentences to people who did not say them, which is the
        # one failure a meeting transcript must not have.
        lines: list[str] = []
        for segment in segments:
            if not isinstance(segment, dict):
                continue
            start = float(segment.get("start") or 0.0)
            stamp = f"{int(start // 60):02d}:{int(start % 60):02d}"
            text = str(segment.get("text") or "").strip()
            if text:
                lines.append(f"{stamp} Speaker 1: {text}")
        return "\n".join(lines)

    async def search_answer(
        self, *, system: str, prompt: str, max_tokens: int = 1024
    ) -> GroundedAnswer:
        raise ProviderError("Groq cannot answer from a live search.")

    async def embed(self, texts: list[str], *, task: str = "document") -> list[list[float]]:
        raise ProviderError("Groq has no embedding model.")

"""Gemini: the sentences the rules decline, and the vectors nothing else can make.

Two jobs, and the second is the one that unblocks a feature.

**Extraction.** Reminders and voice routing both come down to what a person
meant, and both are answered today by rule-based parsers in ``core/``. Those
are good and deliberately conservative — they decline rather than guess — but
every sentence shape they handle is one somebody wrote a pattern for. This is
what gets asked about the rest. The rules still run first.

**Embeddings.** Document search needs them and Anthropic serves none, which
is why ``providers/anthropic.py`` refuses rather than returning zeros. Gemini
serves them, so configuring this driver is what makes PDF question-answering
possible at all.

Two details in here are load-bearing and easy to get wrong.

**The dimension is not the default.** ``gemini-embedding-001`` returns 3072
numbers; ``document_chunks.embedding`` is ``Vector(1536)``. Asking for 1536
is not a truncation hack — the model is trained so that a prefix of the
vector is itself a usable embedding — but it *is* something that has to be
asked for, and a mismatch is a database error on the first insert rather than
anything about search.

**A shortened vector has to be re-normalised.** Only the full-length output
is unit length; a prefix of it is not. The HNSW index is cosine distance, so
un-normalised vectors do not fail — they rank slightly wrongly, forever, with
nothing anywhere to say so. That is why ``_unit`` exists.
"""

from __future__ import annotations

import json
import math
from typing import Any, Literal, cast

import pydantic
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from toktok.config import Settings
from toktok.core.errors import ProviderError
from toktok.db.models import EMBEDDING_DIM
from toktok.logging import get_logger
from toktok.providers.interfaces import StructuredResult

log = get_logger(__name__)

# Gemini's own names for the two halves of a retrieval pair. Kept beside the
# mapping rather than inline so the asymmetry is visible: a question and the
# passage answering it are embedded differently on purpose.
_TASK_TYPES = {"document": "RETRIEVAL_DOCUMENT", "query": "RETRIEVAL_QUERY"}

# Gemini 3 thinks before it answers and cannot be told not to; the most it
# accepts is "think less". Thinking is billed against `max_output_tokens`,
# which the API treats as a hard cutoff over thinking *and* output together —
# so a caller asking for a 400-token summary gets its whole budget eaten by
# reasoning and an empty response back. Callers say how much answer they need,
# as `LlmProvider` promises; this is the room the reasoning takes on top, and
# absorbing it here is why no caller has to know Gemini does this.
_THINKING_HEADROOM = 2048


def _unit(values: list[float]) -> list[float]:
    """Scale a vector to length 1.

    Required because the embeddings are requested shorter than the model's
    native output, and only the full-length vector is normalised. Cosine
    distance over un-normalised vectors is still a number, still ordered, and
    quietly wrong — the kind of bug that never raises and never looks like a
    bug.
    """
    magnitude = math.sqrt(sum(value * value for value in values))
    if magnitude == 0:
        # Degenerate, and not something to paper over with a fabricated
        # direction: every comparison against it would be meaningless.
        raise ProviderError("The embedding service returned an empty vector.")
    return [value / magnitude for value in values]


def _detail(exc: genai_errors.APIError) -> str:
    """Gemini's own description of what it refused.

    Truncated: a rejected schema can come back with the whole schema echoed
    inside the message, and a log line is not the place for that.
    """
    return str(getattr(exc, "message", "") or exc)[:400]


def _nullable(declared: list[Any]) -> dict[str, Any]:
    """`["string", "null"]` in Gemini's dialect.

    JSON Schema says "or null" by listing null as a second type. Gemini's
    schema has a single ``type`` and a separate ``nullable`` flag, and the SDK
    validates that before any request goes out — so an untranslated union does
    not come back as a 400 from Google, it raises inside the client library.
    Which is how this arrived: every reminder returned a bare 500, because
    `REMINDER_SCHEMA` marks four fields nullable and nothing translated them.
    """
    concrete = [item for item in declared if item != "null"]
    if len(concrete) > 1:
        # Gemini has `any_of` for this, but nothing here uses a genuine union
        # and guessing at an encoding nobody exercises is how the next silent
        # break gets written. Refused out loud instead.
        raise ProviderError(f"Gemini cannot express the union type {declared!r}.")
    if not concrete:
        return {"type": "null"}
    return {"type": concrete[0], "nullable": True}


def _closed(schema: dict[str, Any]) -> dict[str, Any]:
    """The caller's schema, in the dialect Gemini actually accepts.

    Gemini's structured-output schema is a subset of JSON Schema: it has no
    ``additionalProperties``, no ``$schema``, no ``$ref``. Sending them is a
    400 rather than something ignored, so they are stripped here instead of
    every caller having to keep two dialects in mind.

    Nullable fields are rewritten rather than stripped — see ``_nullable``.
    The callers' schemas are written in plain JSON Schema on purpose, because
    they are shared with the Anthropic adapter, which takes them as-is.

    Returns a copy — the schemas in ``core/`` are module-level constants
    shared by every request, and a function that looks like it only reads
    should not rewrite them for everybody.
    """
    unsupported = {"additionalProperties", "$schema", "$ref", "$defs", "definitions"}
    result: dict[str, Any] = {}
    for key, value in schema.items():
        if key in unsupported:
            continue
        if key == "type" and isinstance(value, list):
            result.update(_nullable(value))
            continue
        if isinstance(value, dict):
            result[key] = _closed(value)
        elif isinstance(value, list):
            result[key] = [_closed(item) if isinstance(item, dict) else item for item in value]
        else:
            result[key] = value
    return result


class GoogleLlmProvider:
    """Structured extraction and retrieval embeddings, via Gemini."""

    name = "google"

    def __init__(self, settings: Settings) -> None:
        if not settings.google_api_key:
            # At construction, so a deployment that selects this driver with
            # no key fails while starting and names the setting — rather than
            # accepting a recording and failing on the first sentence.
            raise ProviderError(
                "TOKTOK_GOOGLE_API_KEY is not set, but TOKTOK_LLM_DRIVER is 'google'."
            )
        self._model = settings.google_model
        self._embedding_model = settings.google_embedding_model
        self._client = genai.Client(
            api_key=settings.google_api_key,
            http_options=types.HttpOptions(timeout=int(settings.google_timeout_seconds * 1000)),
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

        ``response_schema`` with a JSON mime type is Gemini's constrained
        decoding: the answer is the shape or the request fails. The
        ``LlmProvider`` docstring is explicit that parsing prose is not an
        acceptable fallback, and this is how that promise is kept.
        """
        try:
            response = await self._client.aio.models.generate_content(
                model=self._model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    response_mime_type="application/json",
                    response_schema=_closed(schema),
                    max_output_tokens=max_tokens + _THINKING_HEADROOM,
                    # Every call here is a short structured extraction — one
                    # sentence to an intent, six passages to an answer. Deep
                    # reasoning buys nothing on those and costs the one thing
                    # a person waiting on a spinner notices. LOW rather than
                    # MINIMAL because the flash models document LOW; MINIMAL
                    # is not offered by all of them.
                    thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW),
                ),
            )
        except genai_errors.ClientError as exc:
            # 4xx: our key, our quota, or our request. Logged without the
            # prompt — it is somebody's message. Gemini's own sentence is
            # logged too: on a 400 it names the field it would not accept,
            # and without it every malformed request looks identical from
            # the outside. It describes our request shape, not the text we
            # sent, which is why it is safe to keep here.
            log.warning("gemini.rejected", status=exc.code, detail=_detail(exc))
            raise ProviderError(self._message_for(exc.code)) from exc
        except genai_errors.ServerError as exc:
            log.warning("gemini.unavailable", status=exc.code)
            raise ProviderError("Gemini is unavailable. Try again shortly.") from exc
        except genai_errors.APIError as exc:
            raise ProviderError("Could not reach Gemini. Try again.") from exc
        except pydantic.ValidationError as exc:
            # The SDK validates the schema into its own types before sending
            # anything, so a schema it will not accept raises here rather than
            # coming back as a status code. That is our bug, not Google's, and
            # it used to escape the handler entirely: every reminder returned a
            # bare 500 with "Internal Server Error" in plain text.
            #
            # Logged at error because it means a schema in `core/` is written
            # in a dialect `_closed` does not yet translate, and nothing else
            # will ever say so.
            log.error("gemini.schema_rejected", error=str(exc)[:400])
            raise ProviderError("That request could not be prepared for Gemini.") from exc

        text = (response.text or "").strip()
        if not text:
            # Blocked by a safety filter, or stopped with nothing produced.
            # Either way there is no answer, and saying so beats returning an
            # empty structure that reads like a confident "nothing found".
            raise ProviderError("Gemini returned nothing to read.")

        try:
            data = json.loads(text)
        except ValueError as exc:
            raise ProviderError("Gemini returned something unreadable.") from exc

        if not isinstance(data, dict):
            raise ProviderError("Gemini returned the wrong shape.")

        usage = response.usage_metadata
        log.info(
            "gemini.extracted",
            model=self._model,
            input_tokens=getattr(usage, "prompt_token_count", 0) or 0,
            output_tokens=getattr(usage, "candidates_token_count", 0) or 0,
        )
        return StructuredResult(
            data=data,
            model=self._model,
            input_tokens=getattr(usage, "prompt_token_count", 0) or 0,
            output_tokens=getattr(usage, "candidates_token_count", 0) or 0,
        )

    async def read_image(
        self,
        image: bytes,
        *,
        mime_type: str,
        instruction: str,
        max_tokens: int = 1024,
    ) -> str:
        """Look at the image and answer in prose.

        Prose rather than a structure: what comes back is chunked and
        embedded exactly like a PDF's text, which is what makes an image
        answerable by the machinery documents already use.

        The bytes go inline rather than through the Files API. Images that
        arrive here are capped well below the inline limit by the media
        rules, and an upload-then-reference round trip would double the
        latency of something a person is waiting on.
        """
        try:
            response = await self._client.aio.models.generate_content(
                model=self._model,
                contents=cast(
                    Any,
                    [
                        types.Part.from_bytes(data=image, mime_type=mime_type),
                        instruction,
                    ],
                ),
                config=types.GenerateContentConfig(
                    max_output_tokens=max_tokens + _THINKING_HEADROOM,
                    thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW),
                ),
            )
        except genai_errors.ClientError as exc:
            log.warning("gemini.image_rejected", status=exc.code, detail=_detail(exc))
            raise ProviderError(self._message_for(exc.code)) from exc
        except genai_errors.ServerError as exc:
            raise ProviderError("Gemini is unavailable. Try again shortly.") from exc
        except genai_errors.APIError as exc:
            raise ProviderError("Could not reach Gemini. Try again.") from exc

        text = (response.text or "").strip()
        if not text:
            # A safety block, or thinking that spent the budget. Empty is not
            # an answer: indexed, it would make the picture look like a blank
            # page, and nothing later could tell the difference.
            raise ProviderError("Gemini returned nothing about that image.")
        return text

    async def read_audio(
        self,
        audio: bytes,
        *,
        mime_type: str,
        instruction: str,
        max_tokens: int = 8192,
    ) -> str:
        """Transcribe a recording, with the speakers told apart.

        Inline bytes, which caps this at roughly twenty megabytes of
        request — about an hour of compressed speech. Longer recordings
        need the Files API, and that is a deliberate later problem: the
        caller refuses an oversized file with a sentence about length
        rather than letting the request fail with a size error nobody can
        act on.
        """
        try:
            response = await self._client.aio.models.generate_content(
                model=self._model,
                contents=cast(
                    Any,
                    [
                        types.Part.from_bytes(data=audio, mime_type=mime_type),
                        instruction,
                    ],
                ),
                config=types.GenerateContentConfig(
                    max_output_tokens=max_tokens + _THINKING_HEADROOM,
                    thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW),
                ),
            )
        except genai_errors.ClientError as exc:
            log.warning("gemini.audio_rejected", status=exc.code, detail=_detail(exc))
            raise ProviderError(self._message_for(exc.code)) from exc
        except genai_errors.ServerError as exc:
            raise ProviderError("Gemini is unavailable. Try again shortly.") from exc
        except genai_errors.APIError as exc:
            raise ProviderError("Could not reach Gemini. Try again.") from exc

        text = (response.text or "").strip()
        if not text:
            # A recording that transcribes to nothing is indistinguishable
            # from silence once stored, and every summary built on it would
            # be built on an empty string.
            raise ProviderError("Gemini returned no transcript for that recording.")
        return text

    async def embed(
        self,
        texts: list[str],
        *,
        task: Literal["document", "query"] = "document",
    ) -> list[list[float]]:
        """Vectors for `document_chunks.embedding`, at the width it declares.

        ``output_dimensionality`` is taken from ``EMBEDDING_DIM`` rather than
        written as a number, so the column and the request can never disagree
        silently — changing one is a change to both.
        """
        if not texts:
            return []

        # Widened deliberately: the SDK's `contents` is a union of many
        # content types, and Python's list is invariant, so a `list[str]` is
        # not a `list[str | Image | Part | ...]` however obviously it should
        # be. The values are strings either way.
        contents: list[Any] = list(texts)

        try:
            response = await self._client.aio.models.embed_content(
                model=self._embedding_model,
                contents=contents,
                config=types.EmbedContentConfig(
                    task_type=_TASK_TYPES[task],
                    output_dimensionality=EMBEDDING_DIM,
                ),
            )
        except genai_errors.ClientError as exc:
            log.warning("gemini.embed_rejected", status=exc.code, detail=_detail(exc))
            raise ProviderError(self._message_for(exc.code)) from exc
        except genai_errors.APIError as exc:
            raise ProviderError("Could not reach the embedding service.") from exc

        embeddings = response.embeddings or []
        if len(embeddings) != len(texts):
            # Silently short would misalign every chunk with its vector —
            # the sort of corruption that only shows up as bad answers.
            raise ProviderError("The embedding service returned the wrong number of vectors.")

        vectors: list[list[float]] = []
        for embedding in embeddings:
            values = embedding.values
            if not values:
                raise ProviderError("The embedding service returned an empty vector.")
            vectors.append(_unit(list(values)))
        return vectors

    @staticmethod
    def _message_for(status: int | None) -> str:
        """A sentence somebody can act on, per failure class."""
        if status in (401, 403):
            return "Gemini rejected our credentials."
        if status == 429:
            return "Gemini is busy. Try again in a moment."
        if status == 404:
            # A model the key cannot reach. Named, because the generic
            # sentence sent us looking at request shapes and schemas for
            # hours when the answer was one setting.
            return "Gemini has no model by that name for this key."
        return "Could not read that just now. Try again."

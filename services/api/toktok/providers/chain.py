"""Asking the next provider when this one cannot answer.

One vendor being busy is survivable. One vendor being the only option is
not, and that is what an outage proved: every AI feature in the product went
down together while a second vendor sat there working.

So the LLM is a chain — Gemini first, Groq behind it — and the rule is
narrow. A provider that cannot answer *now* (503, 429, a timeout, a key
that has stopped working) hands over. A provider that says the *request* is
wrong does not: a schema Gemini will not accept will not be accepted by
Groq either, and asking turns one broken call site into every provider
being tried for nothing, at the moment the quota matters most.

## The budget is one budget

Opened once here and shared by everything inside, through a context
variable. Three providers each politely waiting their own 45 seconds is a
two-minute spinner, not resilience.

It is also *divided*, which matters more than it sounds. Gemini retries two
models three times each; left to itself it would spend the whole budget and
Groq would never be reached — a fallback that exists in the code and never
runs is worse than no fallback, because it reads as covered. So each
provider gets an equal share of what is left when its turn comes: with two
providers and 45 seconds, Gemini gets about 22 and Groq inherits the rest.

## What does not fall through

``embed`` and ``search_answer`` go to the first provider only. Groq hosts no
embedding model, and asking a second provider for vectors from a different
model would poison a search index in a way nobody notices for weeks —
embeddings are only comparable to other embeddings from the same model.
Grounded search has no Groq equivalent at all, and an ungrounded answer is
precisely the confidently stale one that path exists to avoid.
"""

from __future__ import annotations

from typing import Any, Literal, cast

from toktok.logging import get_logger
from toktok.providers import budget
from toktok.providers.budget import ProviderUnavailableError
from toktok.providers.interfaces import GroundedAnswer, LlmProvider, StructuredResult

log = get_logger(__name__)


class ChainedLlmProvider:
    """Several providers, tried in order, sharing one budget."""

    def __init__(self, providers: list[LlmProvider]) -> None:
        if not providers:  # pragma: no cover - wiring error
            raise ValueError("a chain needs at least one provider")
        self._providers = providers
        # The name reads as the chain, so a log line says what was available
        # rather than naming only whichever link happened to answer.
        self.name = "+".join(provider.name for provider in providers)

    @property
    def primary(self) -> LlmProvider:
        return self._providers[0]

    async def _through(self, method: str, **kwargs: Any) -> Any:
        """Try each provider in turn, within one divided budget."""
        token = budget.start()
        try:
            last: Exception | None = None
            for index, provider in enumerate(self._providers):
                left = max(budget.remaining(), 0.0)
                share = left / (len(self._providers) - index)
                # A nested budget for this provider's share. Its own retries
                # and model fallbacks run inside this, so it cannot spend the
                # whole thing and leave the next provider unreachable.
                inner = budget.start(share)
                try:
                    answer = await getattr(provider, method)(**kwargs)
                except ProviderUnavailableError as exc:
                    last = exc
                    log.warning(
                        "llm.provider_exhausted",
                        provider=provider.name,
                        method=method,
                        had_seconds=round(share, 1),
                        next_provider=(
                            self._providers[index + 1].name
                            if index + 1 < len(self._providers)
                            else None
                        ),
                    )
                    continue
                finally:
                    budget.finish(inner)

                log.info("llm.answered", provider=provider.name, method=method, attempt=index + 1)
                return answer

            assert last is not None
            raise last
        finally:
            budget.finish(token)

    # -- chained -----------------------------------------------------------
    async def extract(
        self, *, system: str, prompt: str, schema: dict[str, Any], max_tokens: int = 1024
    ) -> StructuredResult:
        answer = await self._through(
            "extract", system=system, prompt=prompt, schema=schema, max_tokens=max_tokens
        )
        return cast(StructuredResult, answer)

    async def read_file(
        self, data: bytes, *, mime_type: str, instruction: str, max_tokens: int = 1024
    ) -> str:
        answer = await self._through(
            "read_file",
            data=data,
            mime_type=mime_type,
            instruction=instruction,
            max_tokens=max_tokens,
        )
        return cast(str, answer)

    async def read_audio(
        self, audio: bytes, *, mime_type: str, instruction: str, max_tokens: int = 8192
    ) -> str:
        answer = await self._through(
            "read_audio",
            audio=audio,
            mime_type=mime_type,
            instruction=instruction,
            max_tokens=max_tokens,
        )
        return cast(str, answer)

    # -- not chained, deliberately -----------------------------------------
    async def search_answer(
        self, *, system: str, prompt: str, max_tokens: int = 1024
    ) -> GroundedAnswer:
        return await self.primary.search_answer(system=system, prompt=prompt, max_tokens=max_tokens)

    async def embed(
        self, texts: list[str], *, task: Literal["document", "query"] = "document"
    ) -> list[list[float]]:
        return await self.primary.embed(texts, task=task)

"""A base for the test doubles that stand in for an LLM.

Every test double here implements the two or three `LlmProvider` methods its
own test exercises, and the double is then passed to a service that wants the
whole protocol. Nothing enforced that gap until `search_answer` was added: ten
doubles stopped conforming at once, `mypy services` went red, and it stayed
red — which is the real cost, because a type-check that always fails reports
nothing. The next genuine error arrives in a job that is already failing and
reads as the same noise.

So the gap is closed in one place. A double inherits this and gets every
member of the protocol; it overrides the ones it needs and the rest refuse.
When the protocol grows again, this file changes and the doubles do not.

## Refusing rather than returning

Each default raises. A double that quietly returned `[]` from `embed` would
let a test pass while the code under test embedded something — which is
precisely the kind of silent wrong behaviour these tests exist to catch. The
message names the method and the class, so a test that trips one says which
double was asked for what.

Doubles that already had a bespoke refusal keep it: "the obligation engine
must never embed" is a design claim about the engine and says more than any
generic sentence could. Those are ordinary overrides and cost nothing.
"""

from __future__ import annotations

from typing import Any, Literal

from toktok.providers.interfaces import GroundedAnswer, StructuredResult


class FakeLlmBase:
    """Every `LlmProvider` method, refusing unless a subclass answers it."""

    name = "fake"

    def _unused(self, method: str) -> AssertionError:
        return AssertionError(
            f"{type(self).__name__} was asked to {method}, which this test does not expect"
        )

    # The protocol's own signatures, spelled out rather than taken as
    # `**kwargs: Any`. A base that accepted anything would be *wider* than
    # every double that spells the real arguments out, and mypy reports a
    # narrower override as an error — so the loose version traded fifty
    # protocol complaints for four override complaints. These are what
    # `LlmProvider` declares; keep them in step with it.
    async def extract(
        self, *, system: str, prompt: str, schema: dict[str, Any], max_tokens: int = 1024
    ) -> StructuredResult:
        raise self._unused("extract")

    async def search_answer(
        self, *, system: str, prompt: str, max_tokens: int = 1024
    ) -> GroundedAnswer:
        raise self._unused("search_answer")

    async def embed(
        self, texts: list[str], *, task: Literal["document", "query"] = "document"
    ) -> list[list[float]]:
        raise self._unused("embed")

    async def read_file(
        self, data: bytes, *, mime_type: str, instruction: str, max_tokens: int = 1024
    ) -> str:
        raise self._unused("read_file")

    async def read_audio(
        self, audio: bytes, *, mime_type: str, instruction: str, max_tokens: int = 8192
    ) -> str:
        raise self._unused("read_audio")

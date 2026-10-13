"""Falling through to the next provider, inside one budget.

An outage took every AI feature down at once while a second vendor sat
there working, which is the whole argument for a chain. These pin the two
things that make a chain worth having and the two that make it dangerous.

Worth having: a provider that cannot answer hands over, and the one that
did answer is named in the log so a bill and an audit record can be read
afterwards.

Dangerous: a chain that spends its whole budget on the first provider never
reaches the second, which is worse than having no fallback because the code
reads as covered. And a chain that falls through on a *bad request* turns
one broken call site into every provider being asked for nothing, at the
moment the quota matters most.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from toktok.core.errors import ProviderError
from toktok.providers import budget
from toktok.providers.budget import BUDGET_SECONDS, OVERLOADED_MESSAGE, ProviderUnavailableError
from toktok.providers.chain import ChainedLlmProvider
from toktok.providers.interfaces import StructuredResult


class Fake:
    """A provider that behaves however the test needs it to."""

    def __init__(self, name: str, *, fails: Exception | None = None, slow: float = 0.0) -> None:
        self.name = name
        self._fails = fails
        self._slow = slow
        self.calls = 0
        self.budget_on_entry: float | None = None

    async def extract(self, **kwargs: Any) -> StructuredResult:
        self.calls += 1
        self.budget_on_entry = budget.remaining()
        if self._slow:
            await asyncio.sleep(self._slow)
        if self._fails is not None:
            raise self._fails
        return StructuredResult(
            data={"from": self.name}, model=self.name, input_tokens=1, output_tokens=1
        )

    async def read_file(self, data: bytes, **kwargs: Any) -> str:
        self.calls += 1
        if self._fails is not None:
            raise self._fails
        return self.name

    async def read_audio(self, audio: bytes, **kwargs: Any) -> str:
        self.calls += 1
        if self._fails is not None:
            raise self._fails
        return self.name

    async def search_answer(self, **kwargs: Any) -> Any:
        self.calls += 1
        return self.name

    async def embed(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
        self.calls += 1
        return [[0.0]]


class TestFallingThrough:
    async def test_the_second_provider_answers_when_the_first_cannot(self) -> None:
        first = Fake("google", fails=ProviderUnavailableError(OVERLOADED_MESSAGE))
        second = Fake("groq")

        result = await ChainedLlmProvider([first, second]).extract(
            system="s", prompt="p", schema={"type": "object"}
        )

        assert result.data == {"from": "groq"}
        assert first.calls == 1 and second.calls == 1

    async def test_the_first_provider_is_not_skipped_when_it_works(self) -> None:
        first = Fake("google")
        second = Fake("groq")

        await ChainedLlmProvider([first, second]).extract(
            system="s", prompt="p", schema={"type": "object"}
        )
        # The cheap one is the default; the other exists for the minutes it
        # is unavailable, not instead of it.
        assert second.calls == 0

    async def test_everything_busy_says_so_rather_than_naming_a_vendor(self) -> None:
        busy = ProviderUnavailableError(OVERLOADED_MESSAGE)
        chain = ChainedLlmProvider([Fake("google", fails=busy), Fake("groq", fails=busy)])

        with pytest.raises(ProviderUnavailableError) as caught:
            await chain.extract(system="s", prompt="p", schema={"type": "object"})
        assert str(caught.value) == OVERLOADED_MESSAGE
        assert "Gemini" not in str(caught.value)
        assert "Groq" not in str(caught.value)

    @pytest.mark.parametrize("method", ["read_file", "read_audio"])
    async def test_the_other_chained_methods_fall_through_too(self, method: str) -> None:
        # Vision and transcription are features too. A chain that covered
        # only `extract` would leave product identification and recordings
        # broken during exactly the outage it was built for.
        first = Fake("google", fails=ProviderUnavailableError(OVERLOADED_MESSAGE))
        second = Fake("groq")
        chain = ChainedLlmProvider([first, second])

        answer = await getattr(chain, method)(b"bytes", mime_type="image/png", instruction="read")
        assert answer == "groq"


class TestWhatMustNotFallThrough:
    async def test_a_bad_request_stops_at_the_first_provider(self) -> None:
        """A schema one vendor rejects will be rejected by the next.

        Falling through would turn one broken call site into every provider
        being asked for nothing — and billed for it — at the moment the
        quota matters most.
        """
        first = Fake("google", fails=ProviderError("that schema is not valid"))
        second = Fake("groq")

        with pytest.raises(ProviderError):
            await ChainedLlmProvider([first, second]).extract(
                system="s", prompt="p", schema={"type": "object"}
            )
        assert second.calls == 0

    async def test_embeddings_are_never_chained(self) -> None:
        """Vectors are only comparable to vectors from the same model.

        A fallback here would poison a search index in a way nobody notices
        for weeks: every query still returns results, they are just slightly
        the wrong ones.
        """
        first = Fake("google")
        second = Fake("groq")

        await ChainedLlmProvider([first, second]).embed(["hello"])
        assert first.calls == 1 and second.calls == 0

    async def test_grounded_search_is_never_chained(self) -> None:
        # An ungrounded answer is precisely the confidently stale one that
        # the grounded path exists to avoid.
        first = Fake("google")
        second = Fake("groq")

        await ChainedLlmProvider([first, second]).search_answer(system="s", prompt="p")
        assert first.calls == 1 and second.calls == 0


class TestTheBudgetIsSharedAndDivided:
    async def test_each_provider_gets_a_share_rather_than_the_lot(self) -> None:
        """The failure mode this prevents is a fallback that never runs.

        Gemini retries two models three times each. Left to spend the whole
        budget it would reach the deadline every time and Groq would never
        be asked — a fallback that exists in the code and never executes,
        which reads as covered and is not.
        """
        first = Fake("google", fails=ProviderUnavailableError(OVERLOADED_MESSAGE))
        second = Fake("groq")

        await ChainedLlmProvider([first, second]).extract(
            system="s", prompt="p", schema={"type": "object"}
        )

        assert first.budget_on_entry is not None
        assert second.budget_on_entry is not None
        # Two providers, so the first gets about half and the second
        # inherits what is left rather than starting from zero.
        assert first.budget_on_entry < BUDGET_SECONDS
        assert second.budget_on_entry > 0

    async def test_one_provider_gets_the_whole_budget(self) -> None:
        only = Fake("google")
        await ChainedLlmProvider([only]).extract(system="s", prompt="p", schema={"type": "object"})
        assert only.budget_on_entry is not None
        assert only.budget_on_entry == pytest.approx(BUDGET_SECONDS, abs=1.0)

    async def test_the_budget_does_not_leak_out_of_the_call(self) -> None:
        # Left open, one slow request would shorten the budget of whatever
        # ran next on the same task — an intermittent, unattributable
        # shortening of somebody else's retries.
        chain = ChainedLlmProvider([Fake("google")])
        await chain.extract(system="s", prompt="p", schema={"type": "object"})
        assert budget.remaining() == pytest.approx(BUDGET_SECONDS, abs=0.01)


class TestItSaysWhoAnswered:
    async def test_the_chain_is_named_after_its_links(self) -> None:
        # So a log line says what was available, not only which one replied.
        chain = ChainedLlmProvider([Fake("google"), Fake("groq")])
        assert chain.name == "google+groq"

    async def test_the_answering_provider_is_logged(self, caplog: pytest.LogCaptureFixture) -> None:
        chain = ChainedLlmProvider(
            [Fake("google", fails=ProviderUnavailableError(OVERLOADED_MESSAGE)), Fake("groq")]
        )
        with caplog.at_level("INFO"):
            await chain.extract(system="s", prompt="p", schema={"type": "object"})

        logged = " ".join(record.getMessage() for record in caplog.records)
        assert "llm.answered" in logged
        assert "groq" in logged

"""Riding out a model that is busy rather than broken.

Every AI feature in the product went down at once — messages, translation,
recordings, voice routing — and none of the usual causes was responsible.
The key was valid, the project was in good standing, the quota was
untouched. Asked directly, Gemini said:

    503 UNAVAILABLE — "This model is currently experiencing high demand.
    Spikes in demand are usually temporary. Please try again later."

Four attempts in five failed that way on ``gemini-3.5-flash-lite`` while
``gemini-3.5-flash`` answered every time, on the same key, in the same
minute. So one model was busy and the other was not, and the app had no
answer to either: one attempt, no wait, and a sentence in front of somebody
that read as though their message had been rejected.

These pin the three things that changed, and — at least as importantly —
the three that must not. Retrying a bad key is paying twice for the same
refusal. Retrying forever is a spinner nobody is watching any more.
Retrying in lockstep across a queue is a volley arriving at an overloaded
model all at once.
"""

from __future__ import annotations

import asyncio
import inspect
from pathlib import Path

import pytest
from google.genai import errors as genai_errors

from toktok.core.errors import ProviderError
from toktok.providers import budget
from toktok.providers.budget import (
    BASE_BACKOFF_SECONDS,
    JITTER_SECONDS,
    MAX_ATTEMPTS,
    OVERLOADED_MESSAGE,
    ProviderUnavailableError,
)
from toktok.providers.google import GoogleLlmProvider, _attempt

PRIMARY = "gemini-3.5-flash-lite"
FALLBACK = "gemini-3.5-flash"


def overloaded() -> genai_errors.ServerError:
    """The exact error that took the product down."""
    return genai_errors.ServerError(
        503,
        {"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}},
    )


def rate_limited() -> genai_errors.ClientError:
    return genai_errors.ClientError(
        429, {"error": {"code": 429, "message": "rate", "status": "RESOURCE_EXHAUSTED"}}
    )


def refused(code: int = 403) -> genai_errors.ClientError:
    return genai_errors.ClientError(code, {"error": {"code": code, "message": "no"}})


@pytest.fixture(autouse=True)
def _no_real_waiting(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Record the backoffs instead of serving them.

    The waits are the behaviour under test, so they are asserted on rather
    than skipped — and a suite that actually slept through them would take
    the better part of a minute to say so.
    """
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    return waits


class TestAModelThatIsBusy:
    async def test_tries_again_rather_than_giving_up_at_once(self) -> None:
        tried: list[str] = []

        async def call(model: str) -> str:
            tried.append(model)
            if len(tried) < 2:
                raise overloaded()
            return "answered"

        assert await _attempt(call, PRIMARY, FALLBACK) == "answered"
        # Second attempt, same model — a blip does not deserve a fallback.
        assert tried == [PRIMARY, PRIMARY]

    async def test_waits_longer_each_time(self, _no_real_waiting: list[float]) -> None:
        async def call(model: str) -> str:
            raise overloaded()

        with pytest.raises(ProviderError):
            await _attempt(call, PRIMARY, None)

        # Doubling, and the jitter sits on top of each one rather than
        # replacing it.
        assert len(_no_real_waiting) == MAX_ATTEMPTS - 1
        for index, waited in enumerate(_no_real_waiting):
            floor = BASE_BACKOFF_SECONDS * (2**index)
            assert floor <= waited < floor + JITTER_SECONDS

    async def test_the_waits_are_not_identical_across_callers(
        self, _no_real_waiting: list[float]
    ) -> None:
        """Jitter, and why it is not decoration.

        A worker draining a backlog retries every job on the same schedule,
        so a fixed backoff turns a queue into a volley arriving at the same
        instant — the one thing an overloaded model least needs.
        """

        async def call(model: str) -> str:
            raise overloaded()

        firsts: list[float] = []
        for _ in range(6):
            _no_real_waiting.clear()
            with pytest.raises(ProviderError):
                await _attempt(call, PRIMARY, None)
            firsts.append(round(_no_real_waiting[0], 6))

        assert len(set(firsts)) > 1, "every caller backed off by exactly the same amount"


class TestTheOtherModel:
    async def test_falls_back_when_the_first_stays_busy(self) -> None:
        tried: list[str] = []

        async def call(model: str) -> str:
            tried.append(model)
            if model == PRIMARY:
                raise overloaded()
            return "answered by the other one"

        assert await _attempt(call, PRIMARY, FALLBACK) == "answered by the other one"
        # Exhausts the primary first. The cheap model is the right default and
        # the expensive one is for the minutes it is unavailable.
        assert tried[:MAX_ATTEMPTS] == [PRIMARY] * MAX_ATTEMPTS
        assert tried[MAX_ATTEMPTS] == FALLBACK

    async def test_gives_up_when_both_are_busy(self) -> None:
        async def call(model: str) -> str:
            raise overloaded()

        with pytest.raises(ProviderError) as caught:
            await _attempt(call, PRIMARY, FALLBACK)
        assert str(caught.value) == OVERLOADED_MESSAGE

    async def test_does_not_call_the_same_model_twice_over(self) -> None:
        # Configuring the fallback to equal the primary is how the fallback is
        # turned off, and it must halve the attempts rather than double them.
        tried: list[str] = []

        async def call(model: str) -> str:
            tried.append(model)
            raise overloaded()

        with pytest.raises(ProviderError):
            await _attempt(call, PRIMARY, PRIMARY)
        assert len(tried) == MAX_ATTEMPTS


class TestWhatMustNotBeRetried:
    @pytest.mark.parametrize("code", [400, 404, 422])
    async def test_a_bad_request_is_raised_immediately(self, code: int) -> None:
        """Our schema, our prompt, our path. Asking again changes nothing.

        And it is not free: every retried 4xx is a second call billed for
        the same refusal, at the moment the quota matters most. These also
        must not fall through to the next provider — a schema Gemini will
        not accept will not be accepted by Groq either, and trying turns one
        broken call site into every provider being asked for nothing.
        """
        tried: list[str] = []

        async def call(model: str) -> str:
            tried.append(model)
            raise refused(code)

        with pytest.raises(genai_errors.ClientError):
            await _attempt(call, PRIMARY, FALLBACK)
        assert tried == [PRIMARY]

    async def test_the_original_error_survives(self) -> None:
        # A 400 must still arrive at the caller as a 400, so the adapter can
        # turn it into a sentence about the request rather than about
        # availability.
        async def call(model: str) -> str:
            raise refused(400)

        with pytest.raises(genai_errors.ClientError) as caught:
            await _attempt(call, PRIMARY, FALLBACK)
        assert caught.value.code == 400


class TestAKeyThatHasStoppedWorking:
    @pytest.mark.parametrize("code", [401, 403])
    async def test_is_not_retried_here(self, code: int) -> None:
        """Retrying and falling through are two decisions, not one.

        A dead key should move the product onto the next provider — the
        adapter raises `ProviderUnavailableError` for exactly that, and
        `test_google.py` pins it. What must not happen is asking the same
        dead key six more times first: it will not have recovered, and the
        attempts spend the budget the next provider needs.

        Conflating the two is the mistake this exists to stop.
        """
        tried: list[str] = []

        async def call(model: str) -> str:
            tried.append(model)
            raise refused(code)

        # `_attempt` itself does not retry credentials — that is the
        # adapter's job, one level up, where the 4xx is turned into an
        # error. Here a 401 is simply not retryable and comes straight back.
        with pytest.raises(genai_errors.ClientError):
            await _attempt(call, PRIMARY, FALLBACK)
        assert tried == [PRIMARY]


class TestRateLimiting:
    async def test_429_is_retried(self) -> None:
        # Rate limiting is the one 4xx worth waiting out: it is a statement
        # about timing rather than about the request.
        tried: list[str] = []

        async def call(model: str) -> str:
            tried.append(model)
            if len(tried) < 2:
                raise rate_limited()
            return "answered"

        assert await _attempt(call, PRIMARY, FALLBACK) == "answered"
        assert len(tried) == 2


class TestWhatSomebodyIsTold:
    def test_does_not_blame_the_person_or_name_a_vendor(self) -> None:
        """The sentence is the only part of this most people will ever see.

        "Gemini is unavailable" names a company they have no relationship
        with and implies their message was the problem. Theirs was not; the
        model was busy.
        """
        assert "Gemini" not in OVERLOADED_MESSAGE
        assert "temporary" in OVERLOADED_MESSAGE.lower()
        assert "try again" in OVERLOADED_MESSAGE.lower()

    def test_says_it_is_nothing_they_did(self) -> None:
        assert "nothing to do with your message" in OVERLOADED_MESSAGE


class TestTheWaitingIsBounded:
    async def test_stops_once_the_budget_is_spent(self) -> None:
        """A retry nobody is still waiting for is not a retry.

        Attempts bound the number of calls; the budget bounds the wall
        clock. A failing call took anywhere from under a second to the full
        30-second client timeout during the outage, so an unbounded chain is
        somewhere between a blink and several minutes — and several minutes
        is a person deciding the app is broken.

        Opened for real rather than with a fake clock: the budget is a
        context variable now, and `remaining()` does not look at the clock at
        all when nobody has opened one. Patching `monotonic` therefore
        measured nothing, which is the sort of test that passes forever
        while checking nothing.
        """
        token = budget.start(0.0)
        tried: list[str] = []

        async def call(model: str) -> str:
            tried.append(model)
            raise overloaded()

        try:
            with pytest.raises(ProviderUnavailableError) as caught:
                await _attempt(call, PRIMARY, FALLBACK)
        finally:
            budget.finish(token)

        # One attempt, then stop. The fallback is never reached: it would
        # double a wait already judged too long.
        assert tried == [PRIMARY]
        assert str(caught.value) == OVERLOADED_MESSAGE

    async def test_a_fast_failure_still_gets_every_attempt(self) -> None:
        # The budget must not cost attempts when the failures are quick,
        # which is the common case — a 503 usually comes back immediately.
        tried: list[str] = []

        async def call(model: str) -> str:
            tried.append(model)
            raise overloaded()

        with pytest.raises(ProviderError):
            await _attempt(call, PRIMARY, FALLBACK)
        assert len(tried) == MAX_ATTEMPTS * 2


class TestTheAuditRecordNamesTheRightModel:
    def test_the_adapter_reports_what_answered(self) -> None:
        """`model=self._model` would name the model that refused.

        `ai_router` writes "extracted by {model}" into the routing row, so
        during an outage every record would credit the model that returned
        503 rather than the one that did the work — and the cost would be
        attributed to the wrong place too.
        """
        source = Path(inspect.getfile(GoogleLlmProvider)).read_text(encoding="utf-8")
        assert 'getattr(response, "model_version", None)' in source

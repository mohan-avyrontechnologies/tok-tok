"""Trying again, and knowing when to stop trying.

Shared by every LLM adapter and by the chain that strings them together,
because the budget has to be one budget. Three providers each politely
waiting 45 seconds is not resilience; it is a two-minute spinner and a
person who has already closed the app.

## Where this came from

An outage where `gemini-3.5-flash-lite` returned 503 "experiencing high
demand" on four attempts in five while `gemini-3.5-flash` answered every
time, on the same key in the same minute. Later the degradation spread to
both. One vendor being busy is survivable; one vendor being the only option
is not, which is why there is now a chain and why the retry logic had to
move somewhere both ends of it could share.

## The two bounds, and why there are two

``MAX_ATTEMPTS`` bounds the *calls*. ``BUDGET_SECONDS`` bounds the
*waiting*. They catch different failures: a fast 503 loop burns attempts
without burning time, and a single call that hangs until the client timeout
burns the clock without burning attempts. Whichever runs out first stops it.

## The deadline is shared, not copied

Set once by the chain and read by every adapter inside it. A deadline
passed as an argument would have to be threaded through five protocol
methods and every call site; a context variable follows the request without
changing a single signature, and is scoped to the task so two concurrent
requests cannot see each other's clock.
"""

from __future__ import annotations

import asyncio
import contextvars
import random
import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

from toktok.core.errors import ProviderError
from toktok.logging import get_logger

log = get_logger(__name__)

T = TypeVar("T")

#: What somebody is told when every provider is busy.
#:
#: Worth getting right: it is the only part of this most people will ever
#: see. It names no vendor — they have no relationship with any of them —
#: says the condition is temporary, and says it is nothing they did, because
#: it is not.
OVERLOADED_MESSAGE = (
    "Tok-Tok's AI is busy right now — that is temporary and nothing to do "
    "with your message. Try again in a moment."
)

#: How many times one model is asked before moving on.
#:
#: Three. These are overload errors, and a model busy now is usually busy a
#: second later; past about three the waiting costs more than it buys.
MAX_ATTEMPTS = 3

#: The longest one operation may spend, across every attempt and every
#: provider in the chain.
#:
#: Measured rather than guessed: a failing call took anywhere from under a
#: second to the full 30-second client timeout, so an unbounded chain is
#: somewhere between a blink and several minutes.
BUDGET_SECONDS = 45.0

#: The first backoff, doubling each time: 0.5s, 1s, 2s.
BASE_BACKOFF_SECONDS = 0.5

#: Added to each wait, at random, in [0, JITTER_SECONDS).
#:
#: Not decoration. A worker draining a backlog retries every job on the same
#: schedule, so fixed backoff turns a queue into a volley arriving at an
#: overloaded model all at once.
JITTER_SECONDS = 0.4


class ProviderUnavailableError(ProviderError):
    """This provider cannot answer now, but another one might.

    The distinction the chain turns on. A 503, a 429, a timeout, a dead key
    — all mean "ask somebody else". A malformed schema or a refused prompt
    does not: it will fail the same way everywhere, and trying costs a
    second call to be told the same thing.

    Adapters raise this after their own retries are spent. Nothing else
    should: a provider that raises it for a bad request turns one broken
    call site into every provider being tried for nothing.
    """

    code = "provider_unavailable"
    message = OVERLOADED_MESSAGE


_deadline: contextvars.ContextVar[float | None] = contextvars.ContextVar(
    "toktok_llm_deadline", default=None
)


def start(seconds: float = BUDGET_SECONDS) -> contextvars.Token[float | None]:
    """Open a budget for this operation. Returns a token to close it with."""
    return _deadline.set(time.monotonic() + seconds)


def finish(token: contextvars.Token[float | None]) -> None:
    _deadline.reset(token)


def remaining() -> float:
    """Seconds left, or the full budget when nobody has opened one.

    An adapter called outside a chain — a test, a script, a one-off — gets
    the whole budget to itself rather than no budget at all, which would
    make it fail on its first retry for reasons it cannot see.
    """
    deadline = _deadline.get()
    if deadline is None:
        return BUDGET_SECONDS
    return deadline - time.monotonic()


def spent() -> bool:
    return remaining() <= 0


async def attempt(
    call: Callable[[str], Awaitable[T]],
    *,
    models: list[str],
    retryable: Callable[[BaseException], bool],
    provider: str,
) -> T:
    """Run ``call`` against each model in turn, retrying what is worth retrying.

    ``models`` is tried in order and is the cheap-first list: the second
    entry exists for the minutes the first is overloaded, so the expensive
    one is paid for only then.

    ``retryable`` is supplied by the adapter because every vendor spells its
    own errors differently, and the shared part is the *policy*, not the
    exception types.

    Raises ``ProviderUnavailableError`` when everything here is spent — which is
    the chain's signal to try the next provider — and raises anything
    non-retryable immediately, unchanged, so the adapter above can turn a
    400 into a sentence about the request rather than about availability.
    """
    first: BaseException | None = None

    for index, model in enumerate(models):
        for tries in range(MAX_ATTEMPTS):
            try:
                return await call(model)
            except Exception as exc:
                if not retryable(exc):
                    raise
                first = first or exc
                left = remaining()
                # Checked after the call, not before, so an operation that
                # arrives with its budget already gone still gets one try.
                last = tries == MAX_ATTEMPTS - 1 or left <= 0
                log.warning(
                    "llm.unavailable",
                    provider=provider,
                    model=model,
                    attempt=tries + 1,
                    status=getattr(exc, "code", None),
                    budget_left_s=round(max(left, 0.0), 1),
                    next_step=(
                        "next model"
                        if last and index + 1 < len(models)
                        else "next provider"
                        if last
                        else "retry"
                    ),
                )
                if last:
                    if left <= 0:
                        raise ProviderUnavailableError(OVERLOADED_MESSAGE) from first
                    break
                await asyncio.sleep(
                    min(
                        BASE_BACKOFF_SECONDS * (2**tries) + random.random() * JITTER_SECONDS,
                        # Never sleep past the end of the budget: waiting out
                        # a deadline is the one thing guaranteed to help
                        # nobody.
                        max(left, 0.0),
                    )
                )

    raise ProviderUnavailableError(OVERLOADED_MESSAGE) from first

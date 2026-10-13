"""How long each request actually took.

Written because a performance report arrived — chats opening in 15 to 30
seconds, messages taking 15 to reach another phone — and there was no way to
answer it from the logs. Nothing recorded a duration. Every number in the
investigation had to be measured from outside, which gives the round trip
including the phone's network and says nothing about which part was slow.

So each request now logs what it cost, and the shape of that log is chosen
to make the next question answerable rather than to look thorough:

``route`` is the template, not the path. ``/v1/conversations/{id}/messages``
groups every conversation together; the filled-in path would scatter one
endpoint's timings across thousands of distinct strings and make an average
impossible to take.

``db_ms`` separates waiting for Postgres from everything else. Without it a
slow request is equally consistent with a missing index, a cold compute, or
CPU starvation on a shared instance — three very different fixes. With it
the first guess is usually right.

``queries`` counts round trips. It is the number that catches an N+1, and it
catches it in a way a duration cannot: forty messages costing eighty queries
is obviously wrong even when the total is fast enough on an idle database.

Nothing here samples or thresholds. A request log that only appears when
something is already slow cannot show you the day it got slower.
"""

from __future__ import annotations

import contextvars
import time

from fastapi import FastAPI
from sqlalchemy import event
from sqlalchemy.engine import Engine
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from toktok.logging import get_logger

log = get_logger(__name__)

#: Requests above this are logged at warning rather than info.
#:
#: One second, because that is roughly where a person stops believing they
#: caused the thing that is happening. A warning rather than an error: a
#: slow request is usually something legitimate taking its time — a long
#: recording, a model call — not a fault. Warm requests on this API answer
#: in about 100ms, so anything over a second is worth a second look.
SLOW_REQUEST_MS = 1000.0


class _Counter:
    """Per-request database totals, kept on the request itself.

    A context variable rather than a global: requests on one process
    interleave, and a module-level counter would attribute one endpoint's
    queries to whichever request happened to finish first.
    """

    __slots__ = ("count", "seconds")

    def __init__(self) -> None:
        self.count = 0
        self.seconds = 0.0


#: The counter for the request being served on this task.
#:
#: Module level, because the two halves below are installed at different
#: moments — the middleware while the app is being built, the engine
#: listeners once the engine exists — and they have to agree on where the
#: count is kept.
_current: contextvars.ContextVar[_Counter | None] = contextvars.ContextVar(
    "toktok_query_counter", default=None
)


def watch_engine(engine: Engine) -> None:
    """Count and time every statement, attributing each to its request.

    Separate from `install` because of a rule that is easy to trip over and
    fails at startup rather than in review: Starlette refuses to accept new
    middleware once an application has started, and the engine does not
    exist until it has. So the middleware goes on at construction and this
    goes on during the lifespan.
    """

    @event.listens_for(engine, "before_cursor_execute")
    def _before(conn, cursor, statement, parameters, context, executemany):  # type: ignore[no-untyped-def]
        context._toktok_started = time.perf_counter()

    @event.listens_for(engine, "after_cursor_execute")
    def _after(conn, cursor, statement, parameters, context, executemany):  # type: ignore[no-untyped-def]
        counter = _current.get()
        if counter is None:
            return
        counter.count += 1
        counter.seconds += time.perf_counter() - getattr(context, "_toktok_started", 0.0)


class TimingMiddleware:
    """Raw ASGI, deliberately — not ``@app.middleware("http")``.

    That decorator builds a ``BaseHTTPMiddleware``, which runs the rest of
    the application in a *separate anyio task* and streams the response back
    through a memory stream. It is the documented way to add middleware and
    it broke ten integration tests the moment it went on: sending a message
    then reading it back answered "that conversation does not exist",
    because the request's transaction no longer settled before the next
    request began.

    Nothing about measuring a duration needs a second task. This wraps the
    call in the same one, so the ordering of everything downstream is
    exactly as it was with no middleware at all — which, for something whose
    entire purpose is to observe, is the only acceptable shape.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Websockets and lifespan are not requests and have no route; the
        # socket connection in particular would otherwise be logged once,
        # with a duration of however long somebody had the app open.
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        counter = _Counter()
        token = _current.set(counter)
        started = time.perf_counter()
        status = 0

        async def observe(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = int(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, observe)
        finally:
            _current.reset(token)
            total_ms = (time.perf_counter() - started) * 1000
            # The route template, so one endpoint's timings land under one
            # name. Absent on a 404, where the path matched nothing.
            route = scope.get("route")
            where = getattr(route, "path", None) or scope.get("path", "")

            emit = log.warning if total_ms >= SLOW_REQUEST_MS else log.info
            emit(
                "http.request",
                method=scope.get("method", ""),
                route=where,
                status=status,
                total_ms=round(total_ms, 1),
                db_ms=round(counter.seconds * 1000, 1),
                queries=counter.count,
            )


def install(app: FastAPI) -> None:
    """Log a line per request, with its database cost broken out."""
    app.add_middleware(TimingMiddleware)

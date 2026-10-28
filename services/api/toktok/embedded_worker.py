"""Running the queue inside the API process.

A compromise, and worth naming as one. The architecture wants a separate
worker: the API enqueues by name and never imports a task, so the two deploy
independently and a slow job cannot touch request latency. That is still the
shape the code is in, and `services/worker` still runs standalone.

What this adds is a way to host the same worker inside the API when there is
nowhere else to put it. Render has no free tier for background workers, so on
a free deployment the alternative is not "a tidier worker" — it is no worker
at all, which means no push and no reminders firing. One process running both
is worse than two; it is much better than one process running half the
product.

Two consequences of that choice, stated plainly rather than discovered:

- **The worker shares the API's CPU.** At this scale that is a non-issue; a
  reminder sweep is one indexed query a minute.
- **A hibernating API is a stopped worker.** This was the reminder bug for
  as long as the API was on a free instance: those sleep after fifteen
  minutes idle, a sleeping container runs no cron, and so a reminder due at
  11:00 fired only if something happened to wake the service first. Message
  push looked fine throughout, because sending a message *is* a request and
  a request wakes the container — which is why the symptom was "reminders
  are unreliable" rather than "the server is down".

  The API is on Starter now and does not sleep, so the sweep runs every
  minute as intended. The constraint is recorded rather than deleted: moving
  back to a sleeping plan would reintroduce it silently, and the phone's own
  alarms — which never involved the server — would go on working well enough
  to hide it.

The import of `toktok_worker` is deliberately *inside* the function. The rule
that the API never imports a worker task still holds for every deployment
that does not opt into this one — an import at module scope would make the
dependency unconditional and quietly true everywhere.
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from arq.connections import RedisSettings
from arq.worker import Worker

from toktok.config import Settings
from toktok.logging import get_logger
from toktok.providers.registry import get_push_provider

log = get_logger(__name__)


async def _on_startup(ctx: dict[str, Any]) -> None:
    """Validate what the standalone worker validates, and nothing more.

    Deliberately *not* `toktok_worker.main.startup`. That one configures
    logging and opens the database engine, both of which the API has already
    done — and its shutdown disposes the engine, which here belongs to the API
    and is still in use by every request in flight. Sharing a process means
    sharing a lifecycle, and the host owns it.

    Resolving the push provider is kept, because it is the one check worth
    having: a driver set to firebase with no credential fails here rather than
    a minute later, mid-sweep, after a batch of reminders has been marked as
    fired.
    """
    provider = get_push_provider()
    log.info("worker.embedded_startup", push_driver=provider.name)


async def _on_shutdown(ctx: dict[str, Any]) -> None:
    log.info("worker.embedded_shutdown")


def start(settings: Settings) -> tuple[Worker, asyncio.Task[None]]:
    """Run the worker's functions and cron jobs on this event loop.

    Returns both the worker and its task: the worker so it can be closed
    cleanly, the task so the caller can await it and so a crash is visible
    rather than a silently dead queue.
    """
    from toktok_worker.main import WorkerSettings

    worker = Worker(
        functions=WorkerSettings.functions,
        cron_jobs=WorkerSettings.cron_jobs,
        redis_settings=RedisSettings.from_dsn(settings.redis_url),
        on_startup=_on_startup,
        on_shutdown=_on_shutdown,
        job_timeout=WorkerSettings.job_timeout,
        max_tries=WorkerSettings.max_tries,
        health_check_interval=WorkerSettings.health_check_interval,
        # Copied across like the four above it, and the reason is this file's
        # whole hazard: `Worker` is constructed by hand here rather than from
        # `WorkerSettings`, so anything added there and not added here is a
        # setting that applies to the standalone worker nobody runs and not to
        # the embedded one that serves production.
        #
        # This one is a bill. See `WorkerSettings.poll_delay`: at arq's 0.5s
        # default the worker issues roughly 350,000 Redis commands a day
        # being told there is nothing to do.
        poll_delay=WorkerSettings.poll_delay,
        # Uvicorn owns SIGTERM. A second handler installed over the top of it
        # is how a container stops responding to the signal that stops it.
        handle_signals=False,
    )

    task = asyncio.create_task(worker.async_run(), name="embedded-arq-worker")

    def _report(finished: asyncio.Task[None]) -> None:
        # A worker that dies leaves an API that looks entirely healthy and
        # quietly stops delivering anything. Worth a log line that says so.
        if finished.cancelled():
            return
        error = finished.exception()
        if error is not None:
            log.error("worker.embedded_died", error=type(error).__name__, detail=str(error))

    task.add_done_callback(_report)
    return worker, task


async def stop(worker: Worker, task: asyncio.Task[None]) -> None:
    """Let an in-flight job finish, then stop consuming.

    `AttributeError` is suppressed for one specific reason, and only on the
    way out. arq's `close()` contains:

        if not self._handle_signals:
            self.handle_sig(signal.SIGUSR1)

    — so the branch runs *because* we asked it not to install signal handlers,
    which is right for a worker living inside the API. `SIGUSR1` does not
    exist on Windows, so every shutdown there raises while tearing down a
    worker that has already stopped.

    On Linux, where this deploys, the line is harmless and nothing is
    suppressed. On a developer's Windows machine it would otherwise print a
    traceback on every restart and fail every test that builds the app.
    """
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    with contextlib.suppress(AttributeError):
        await worker.close()

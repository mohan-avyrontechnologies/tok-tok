"""ARQ worker.

Shares the API's settings, database session and provider registry — the
whole reason the backend is asyncio end to end is that a worker calling an
ASR endpoint uses the same httpx client and the same async session as a
request handler, with no sync/async bridge on every task.

Each pipeline stage in the plan is a task here: transcription, intent
extraction, recipient resolution, document extraction, embedding, push
fan-out. They arrive with their phases; the harness is what P0 delivers.
"""

from __future__ import annotations

from typing import Any, ClassVar

from arq import cron
from arq.connections import RedisSettings

from toktok.config import get_settings
from toktok.db.session import dispose_engine, init_engine
from toktok.logging import configure_logging, get_logger
from toktok.providers.registry import get_push_provider
from toktok_worker.tasks.assist import read_for_commitments
from toktok_worker.tasks.health import ping
from toktok_worker.tasks.media import generate_thumbnail
from toktok_worker.tasks.obligations import (
    announce_obligation_done,
    read_recording_obligations,
    sweep_obligations,
)
from toktok_worker.tasks.push import push_message
from toktok_worker.tasks.recordings import transcribe_recording
from toktok_worker.tasks.reminders import sweep_due_reminders
from toktok_worker.tasks.translate import translate_message

log = get_logger(__name__)


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    configure_logging(settings)
    init_engine(settings)
    ctx["settings"] = settings

    # Build the push provider now, so a bad configuration is a worker that
    # refuses to start and names the setting.
    #
    # Not fussiness. The sweep resolves the provider *after* it has marked a
    # batch of reminders as fired — that ordering is deliberate, so a slow
    # vendor cannot hold row locks — which means a driver that raises on
    # construction would consume reminders and then die before either the
    # socket event or the push went out. Once a minute, silently, with the
    # rows already recorded as delivered. Failing here instead turns that into
    # a deploy that does not come up, with `TOKTOK_FIREBASE_CREDENTIALS` in
    # the first line of the log.
    #
    # `get_push_provider` is memoised, so this is also the only construction
    # that ever happens.
    push = get_push_provider()

    log.info("worker.startup", env=settings.env, push_driver=push.name)


async def shutdown(ctx: dict[str, Any]) -> None:
    await dispose_engine()
    log.info("worker.shutdown")


class WorkerSettings:
    """Discovered by ``arq toktok_worker.main.WorkerSettings``."""

    functions: ClassVar[list[Any]] = [
        ping,
        generate_thumbnail,
        push_message,
        read_for_commitments,
        transcribe_recording,
        read_recording_obligations,
        announce_obligation_done,
        translate_message,
    ]

    # Reminders are the first thing in this product that has to happen
    # without anyone asking. Once a minute is the resolution a person
    # actually perceives — a reminder set for 10:00 arriving at 10:00:45 is
    # on time, and one arriving at 10:05 is late.
    #
    # `run_at_startup` is off on purpose: a deploy that restarts several
    # workers at once would otherwise have all of them sweep simultaneously,
    # and while SKIP LOCKED makes that safe it is still a thundering herd
    # against the database for no benefit.
    cron_jobs: ClassVar[list[Any]] = [
        cron(
            sweep_due_reminders,
            second=0,
            run_at_startup=False,
            # The sweep is idempotent between runs but there is no reason to
            # stack them: if one pass is still draining a backlog, the next
            # minute's pass would contend for the same rows.
            max_tries=1,
            timeout=120,
        ),
        # Every five minutes, not every minute. The reminder sweep above needs
        # the minute because a reminder set for 10:00 arriving at 10:05 is
        # late. The smallest interval in the obligation policy is fifteen
        # minutes, so a minute of resolution here would be four-fifths of the
        # passes doing nothing.
        cron(
            sweep_obligations,
            minute={0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55},
            second=30,
            run_at_startup=False,
            max_tries=1,
            timeout=120,
        ),
    ]

    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)

    # Generous, because an ASR call on a long clip is slow but must not be
    # abandoned halfway; P5 tunes this against the real latency budget.
    job_timeout = 300
    max_tries = 3
    health_check_interval = 30

    # How often the worker asks Redis whether there is anything to do.
    #
    # arq's default is 0.5s, and this is a bill rather than a performance
    # setting. The worker polls whether or not anything is queued, so at the
    # default it issues a few commands every second for ever — on the order of
    # 350,000 a day before a single message is sent. Against a metered Redis
    # that is the dominant line on the invoice, and it is spent almost
    # entirely on being told "nothing".
    #
    # Two seconds costs up to 1.5s of extra latency before a queued job
    # starts, and the queue's jobs can afford it: a push notification, reading
    # a message for commitments, a translation, a transcription. None is a
    # thing somebody is watching a spinner for.
    #
    # What it does *not* delay is reminders. Those are cron jobs — evaluated
    # in the same loop, so up to two seconds late, which is nothing against a
    # reminder's own fifteen-minute interval.
    #
    # Measured in commands rather than guessed at:
    #
    #     0.5s   ~4/sec   ~350k/day   ~10.4M/month
    #     2s     ~1/sec    ~86k/day    ~2.6M/month
    #
    # Raise it further only if the queue's latency stops mattering. Ten
    # seconds would fit inside a 500k-a-month free tier and would also mean a
    # message's push notification arriving ten seconds after the message.
    poll_delay = 2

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

from arq.connections import RedisSettings

from toktok.config import get_settings
from toktok.db.session import dispose_engine, init_engine
from toktok.logging import configure_logging, get_logger
from toktok_worker.tasks.health import ping
from toktok_worker.tasks.media import generate_thumbnail

log = get_logger(__name__)


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    configure_logging(settings)
    init_engine(settings)
    ctx["settings"] = settings
    log.info("worker.startup", env=settings.env)


async def shutdown(ctx: dict[str, Any]) -> None:
    await dispose_engine()
    log.info("worker.shutdown")


class WorkerSettings:
    """Discovered by ``arq toktok_worker.main.WorkerSettings``."""

    functions: ClassVar[list[Any]] = [ping, generate_thumbnail]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)

    # Generous, because an ASR call on a long clip is slow but must not be
    # abandoned halfway; P5 tunes this against the real latency budget.
    job_timeout = 300
    max_tries = 3
    health_check_interval = 30

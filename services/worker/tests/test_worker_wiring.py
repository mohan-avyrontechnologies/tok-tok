"""Worker configuration.

Structural checks only — running a task needs Redis, which is what the
integration-marked round-trip in CI covers.
"""

from __future__ import annotations

from toktok_worker.main import WorkerSettings, shutdown, startup


def test_tasks_are_registered() -> None:
    names = {fn.__name__ for fn in WorkerSettings.functions}
    assert "ping" in names


def test_lifecycle_hooks_are_wired() -> None:
    assert WorkerSettings.on_startup is startup
    assert WorkerSettings.on_shutdown is shutdown


def test_redis_points_at_configured_instance() -> None:
    from toktok.config import get_settings

    assert str(WorkerSettings.redis_settings.port) in get_settings().redis_url


def test_timeout_allows_a_slow_transcription() -> None:
    """A long voice note must not be abandoned mid-transcription."""
    assert WorkerSettings.job_timeout >= 120
    assert WorkerSettings.max_tries >= 2


def test_the_queue_is_not_polled_four_times_a_second() -> None:
    """arq's default is a bill, not a performance setting.

    The worker polls whether or not anything is queued, so at 0.5s it issues
    roughly 350,000 Redis commands a day to be told there is nothing to do.
    Against a metered Redis that is the largest line on the invoice.

    One second is the ceiling here rather than two, so that somebody tuning
    this for latency has room to move without the test becoming the thing
    they argue with.
    """
    assert WorkerSettings.poll_delay >= 1


#: Settings that exist on `WorkerSettings` and have to be handed to the
#: embedded worker by hand.
#:
#: `embedded_worker.start` constructs `arq.Worker` itself rather than from
#: `WorkerSettings`, because uvicorn owns the signal handlers and the worker
#: has to share the API's event loop. The cost of that is this list: anything
#: added to `WorkerSettings` and not passed through applies to the standalone
#: worker — which nothing deploys — and not to the embedded one, which is
#: what serves production.
#:
#: `poll_delay` was added and not passed through, which is what this exists to
#: catch. The symptom would have been a Redis bill unchanged by the setting
#: that was supposed to halve it, with nothing failing anywhere.
MUST_BE_MIRRORED = (
    "functions",
    "cron_jobs",
    "job_timeout",
    "max_tries",
    "health_check_interval",
    "poll_delay",
)


def test_the_embedded_worker_is_given_every_setting() -> None:
    """A text check, deliberately.

    Calling `start()` would be the real test and it cannot be done here: it
    creates a task that connects to Redis, which is the infrastructure this
    module exists to avoid needing. Reading the source is enough to catch the
    mistake this is about — a setting declared in one file and never passed in
    the other.
    """
    from pathlib import Path

    import toktok.embedded_worker as embedded

    source = Path(embedded.__file__).read_text(encoding="utf-8")
    missing = [name for name in MUST_BE_MIRRORED if f"WorkerSettings.{name}" not in source]
    assert missing == [], (
        f"embedded_worker.start does not pass {missing}. "
        "Settings it does not pass apply only to the standalone worker, "
        "which nothing deploys."
    )

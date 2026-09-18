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

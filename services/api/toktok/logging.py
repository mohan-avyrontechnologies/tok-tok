"""structlog configuration.

Console-friendly in local development, JSON in anything shared, so log
aggregation and OpenTelemetry correlation work without a second code path.
"""

from __future__ import annotations

import logging
import sys

import structlog

from toktok.config import Settings


def _ensure_utf8_output() -> None:
    """Make stdout and stderr able to carry the characters we log.

    Windows gives a console whose default encoding is the system codepage —
    cp1252 here — and arq formats its own job lines with `←` and `●`. Neither
    fits, so `logging` raises `UnicodeEncodeError` *while handling a log
    record*, prints a thirty-line traceback about it, and does that once per
    completed job. Two cron sweeps a minute turns the local log into something
    nobody reads, which is how a real error hides in plain sight.

    Fixed here rather than with `PYTHONIOENCODING` in a run script because the
    variable has to be set before the interpreter starts: `.env` is read by
    pydantic-settings long after that, and `npm run dev:api` would need a
    different incantation per shell. This runs in every process that logs,
    which is every process.

    Not a Windows-only branch. Any environment that hands us a non-UTF-8
    stream has the same problem, and `reconfigure` on a stream that is already
    UTF-8 is a no-op. `errors="replace"` is the belt and braces: a character
    that still cannot be encoded should cost us a `?` in a log line, never a
    traceback on top of whatever we were trying to report.
    """
    for stream in (sys.stdout, sys.stderr):
        # Absent under pytest's capture and some WSGI hosts, which replace the
        # streams with objects that have no such method.
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            # A stream that refuses is a stream we log to as it is. Worth
            # nothing more than carrying on: the alternative is failing to
            # start over the formatting of a log line.
            continue


def configure_logging(settings: Settings) -> None:
    _ensure_utf8_output()

    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
    )

    shared: list[structlog.typing.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    renderer: structlog.typing.Processor = (
        structlog.processors.JSONRenderer()
        if settings.log_json or settings.is_production
        else structlog.dev.ConsoleRenderer(colors=False)
    )

    structlog.configure(
        processors=[*shared, renderer],
        wrapper_class=structlog.stdlib.BoundLogger,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    return structlog.stdlib.get_logger(name)

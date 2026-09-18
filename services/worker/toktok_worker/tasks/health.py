"""A task that proves the queue round-trips.

Enqueue it and read the result back to confirm API -> Redis -> worker -> Redis
works before any real pipeline depends on it.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import text

from toktok.db.session import session_scope
from toktok.logging import get_logger

log = get_logger(__name__)


async def ping(ctx: dict[str, Any], message: str = "ping") -> dict[str, Any]:
    """Echo, and touch the database so the worker's own DB path is exercised."""
    async with session_scope() as session:
        result = await session.execute(text("SELECT 1"))
        db_ok = result.scalar_one() == 1

    log.info("worker.ping", message=message, db_ok=db_ok)
    return {
        "message": message,
        "db_ok": db_ok,
        "job_id": ctx.get("job_id"),
        "at": dt.datetime.now(dt.UTC).isoformat(),
    }

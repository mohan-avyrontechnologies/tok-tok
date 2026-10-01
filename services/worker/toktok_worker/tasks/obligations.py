"""The obligation engine's two background jobs.

`read_recording_obligations` runs after a transcription lands, turning the
action items of a meeting into obligations that can be accepted, chased,
completed and reassigned — which a list of strings on a summary cannot be.
Its own job rather than part of transcription, so a meeting's summary appears
the moment it is read and is never held up by, or lost with, this pass.

`sweep_obligations` is the clock. In Phase 1 it moves states and reschedules
and tells nobody anything: `obligations_notify` is off, because the old
reply-watch path is still sending the reminders people rely on and two systems
nudging the same person about the same task is worse than either alone.

So this sweep's value right now is the log. It runs against real data and says
what the new engine *would* have done, which is the evidence Phase 2 needs.
"""

from __future__ import annotations

from typing import Any

from toktok.config import get_settings
from toktok.db.session import session_scope
from toktok.logging import get_logger
from toktok.modules.obligations.engine import ObligationEngine
from toktok.providers.registry import get_llm_provider

log = get_logger(__name__)


async def read_recording_obligations(ctx: dict[str, Any], recording_id: str) -> dict[str, Any]:
    """The action items of one recording, as obligations.

    Failure is logged and swallowed, like every other reading job here. A
    meeting whose action items were not tracked is a meeting with a summary,
    which is what the product did last week; a job that retried for ever
    because one transcript upset the name matching would be a queue that stops
    delivering everything else.
    """
    async with session_scope() as db:
        try:
            created = await ObligationEngine(db, get_llm_provider()).read_recording(recording_id)
        except Exception as exc:
            log.warning(
                "obligation.recording_failed",
                recording_id=recording_id,
                error=type(exc).__name__,
            )
            return {"ok": False, "error": type(exc).__name__}
    return {"ok": True, "created": len(created)}


async def sweep_obligations(ctx: dict[str, Any]) -> dict[str, int]:
    """Everything the passage of time has changed.

    Runs every five minutes rather than every minute. The reminder sweep needs
    the minute because a reminder set for 10:00 arriving at 10:05 is late; the
    smallest interval in this policy is fifteen minutes, so a minute of
    resolution would be four-fifths of the work done for nothing.
    """
    settings = get_settings()
    async with session_scope() as db:
        counts = await ObligationEngine(db, get_llm_provider()).sweep(settings=settings)
    if any(counts.values()):
        log.info("obligation.swept", notify=settings.obligations_notify, **counts)
    return counts

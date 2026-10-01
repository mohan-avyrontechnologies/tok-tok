"""Turning an hour of audio into something readable.

The slowest job this queue runs — minutes of model time for a long meeting
— which is exactly why it is a job. Nobody holds a request open for it: the
recording comes back `transcribing` and becomes `ready` on its own.

Failures are written to the row rather than raised. A recording that could
not be transcribed is still the person's recording, and it should sit in
their list saying what went wrong, with its audio intact so it can be tried
again. A raised exception would retry, re-send the audio, and cost the same
model call once per attempt for a recording that will fail the same way.
"""

from __future__ import annotations

from typing import Any

from toktok.db.session import session_scope
from toktok.jobs import READ_RECORDING_OBLIGATIONS, enqueue
from toktok.logging import get_logger
from toktok.modules.recordings.service import RecordingService
from toktok.providers.registry import get_llm_provider, get_storage_provider

log = get_logger(__name__)


async def transcribe_recording(ctx: dict[str, Any], recording_id: str) -> dict[str, Any]:
    async with session_scope() as db:
        service = RecordingService(db, get_storage_provider(), get_llm_provider())
        try:
            recording = await service.transcribe(recording_id)
        except Exception as exc:
            # Only the unexpected reaches here — `transcribe` writes the
            # ordinary failures to the row itself. This is a bug or an
            # outage, and the recording must not be left saying
            # "transcribing" for ever.
            log.warning(
                "recordings.job_failed", recording_id=recording_id, error=type(exc).__name__
            )
            from toktok.db.models import Recording

            row = await db.get(Recording, recording_id)
            if row is not None and row.status == "transcribing":
                row.status = "failed"
                row.error = "That recording could not be read. The audio is still here."
            return {"ok": False, "error": type(exc).__name__}

    # Queued, not awaited, and only for a reading that worked. Turning the
    # action items into obligations is a second model call on a job that has
    # already taken minutes, and a recording is useful to its owner the moment
    # the summary exists.
    if recording.status == "ready":
        await enqueue(READ_RECORDING_OBLIGATIONS, recording_id)

    return {"ok": True, "status": recording.status}

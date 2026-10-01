"""Enqueuing background work.

The API never imports a worker task. It names one, and the worker owns the
implementation — otherwise the two services would have to be deployed in
lockstep.

Enqueue failures are logged and swallowed on purpose: a thumbnail that never
gets generated is a picture without a preview, which is a far better outcome
than a send that fails because Redis hiccuped.
"""

from __future__ import annotations

from typing import Any

from arq import create_pool
from arq.connections import RedisSettings

from toktok.config import get_settings
from toktok.logging import get_logger

log = get_logger(__name__)

GENERATE_THUMBNAIL = "generate_thumbnail"
# Notifying the members of a conversation who are not connected. Queued rather
# than awaited in the handler: the sender should not wait on Google to find out
# their message was accepted, and a push that fails must not fail the send.
PUSH_MESSAGE = "push_message"
# Reading a message for things somebody will need reminding of. Separate
# from the push so a model call can never delay a notification.
READ_FOR_COMMITMENTS = "read_for_commitments"
# An hour of audio into a transcript and a summary. The slowest job here,
# which is exactly why it is one.
TRANSCRIBE_RECORDING = "transcribe_recording"
# Turning a finished recording's action items into tracked obligations.
# Queued after transcription rather than done inside it: a meeting's summary
# should appear as soon as it is read, and must not wait on — or be lost by —
# the obligation pass.
READ_RECORDING_OBLIGATIONS = "read_recording_obligations"


async def enqueue(task: str, *args: Any) -> str | None:
    """Queue a job. Returns its id, or None if queuing failed."""
    try:
        pool = await create_pool(RedisSettings.from_dsn(get_settings().redis_url))
        try:
            job = await pool.enqueue_job(task, *args)
        finally:
            await pool.aclose()
    except Exception as exc:
        log.warning("jobs.enqueue_failed", task=task, error=str(exc))
        return None
    return job.job_id if job else None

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
# Rendering a message in the languages its readers chose. Queued rather than
# done on read: a thread opening must never wait on a translation provider,
# so the original is shown until this lands and `message:translated` fills it
# in.
TRANSLATE_MESSAGE = "translate_message"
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


async def after_message_sent(message_id: str) -> None:
    """Everything that happens because a message now exists.

    One function because there are three ways to send one — the REST
    endpoint, the socket handler, and voice routing — and until now each
    carried its own idea of what followed. They had drifted into three
    different answers:

      REST    push + commitments
      socket  push only
      voice   nothing at all

    The third is the one that showed. A message spoken rather than typed
    was delivered to the thread and then dropped out of the system: never
    classified, so no category and no label; never pushed, so no
    notification; never announced, so no spoken line; never read for
    commitments. It simply appeared in the chat the next time the app was
    opened, which is exactly what was reported.

    Nothing here is awaited by a sender. `enqueue` swallows its own
    failures, so a queue that is briefly unavailable costs a notification
    rather than the message.
    """
    await enqueue(PUSH_MESSAGE, message_id)
    # Rendered for whoever reads in another language. Separate from the push
    # for the same reason the commitment read is: it is a model call, and the
    # notification is what somebody is waiting for.
    await enqueue(TRANSLATE_MESSAGE, message_id)
    # A separate job from the push, not part of it: reading a message for
    # commitments is a model call, and nobody should wait longer for their
    # notification because somebody else made a promise.
    await enqueue(READ_FOR_COMMITMENTS, message_id)

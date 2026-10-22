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

import socketio
from redis.asyncio import Redis
from sqlalchemy import select

from toktok.config import get_settings
from toktok.core.announcements import spoken_alert_line
from toktok.db.models import Device, User
from toktok.db.session import session_scope
from toktok.logging import get_logger
from toktok.modules.obligations.engine import Nudge, ObligationEngine
from toktok.providers.interfaces import PushProvider
from toktok.providers.registry import get_llm_provider, get_push_provider
from toktok.realtime import presence
from toktok.realtime.broadcast import broadcast_obligation_due
from toktok_worker.tasks.push import prune
from toktok_worker.tasks.spoken import Spoken, channel_for, send_spoken_push


def _emitter() -> socketio.AsyncRedisManager:
    """A write-only handle on the same Socket.IO bus the API serves.

    The worker has no HTTP server and no connected clients of its own. Going
    through the Redis manager is what lets it emit into a room whose sockets
    are attached to an entirely different process.
    """
    return socketio.AsyncRedisManager(get_settings().redis_url, write_only=True)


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
    """Everything the passage of time has changed, and everybody it concerns.

    Runs every five minutes rather than every minute. The reminder sweep needs
    the minute because a reminder set for 10:00 arriving at 10:05 is late; the
    smallest interval in this policy is fifteen minutes, so a minute of
    resolution would be four-fifths of the work done for nothing.

    Two phases, and the split is the point. The sweep decides inside a
    transaction and returns what to say; delivery happens after it, with the
    rows committed and the locks released. A push vendor taking four seconds
    must not be four seconds during which nobody can read their own list.
    """
    settings = get_settings()
    async with session_scope() as db:
        counts, nudges = await ObligationEngine(db, get_llm_provider()).sweep(settings=settings)

    delivered: dict[str, int] = {}
    if nudges:
        delivered = await _deliver(nudges, ctx)

    if any(counts.values()) or delivered:
        log.info(
            "obligation.swept",
            notify=settings.obligations_notify,
            **counts,
            **delivered,
        )
    return {**counts, **delivered}


# The Android channel obligations arrive on. A notch below reminders: a
# reminder is a moment the person asked to be interrupted at, an obligation
# nudge is the assistant forming an opinion about their work. Giving both MAX
# importance is how an assistant becomes the thing people turn off.
#
# Must match `CHANNELS.obligation` in apps/mobile/lib/alarms.ts. A channel name
# the device does not know falls back to a silent default, so these two strings
# have to agree across the two codebases.
OBLIGATION_CHANNEL = "obligations-v1"

# The category carrying Done and Snooze for an obligation. Same caveat as the
# reminder one: proven on locally scheduled notifications, unverified on a
# remote payload — see `REMINDER_CATEGORY` in tasks/reminders.py.
OBLIGATION_CATEGORY = "obligation-actions-v1"

# Where an insistent task arrives instead.
#
# The reminder channel, which carries sixty seconds of alarm at
# `IMPORTANCE_MAX` — the same one a reminder the person set themselves uses,
# and the closest thing to "nag with the native alarm" that is actually
# reliable.
#
# ## Why not the native ringer
#
# It was asked for, and the honest answer is that the mechanism it needs has
# just been measured failing. Starting the native alarm from a push requires a
# data-only message, and those are dropped by Samsung's battery manager for a
# sleeping app *and* demoted by Firebase's own rule about high-priority
# messages that never produce a visible notification. That is what made spoken
# announcements silent for three days.
#
# A `notification` push on a loud channel goes through the path that is
# proven: the system draws it and plays the channel's sound whether or not any
# of this app can run. It is one sixty-second alarm rather than a loop the app
# controls, and the loop is supplied by the sweep coming round again — every
# five minutes for an important or medical task.
NAGGING_ALARM_CHANNEL = "reminders-v3"

#: What a nudge is titled, by why it is being sent. The title is the whole of
#: what most people read, so it says what has happened rather than naming the
#: product: "Due soon" is information, "Tok-Tok" is not.
_TITLES = {
    "awaiting_response": "Waiting on you",
    "deadline_approaching": "Due soon",
    "deadline_passed": "Overdue",
    "escalation": "No response yet",
    # A place or a time trigger has fired and this is the repeating chase.
    # Second person and present tense, because unlike every other title here
    # it is about something to do *now*, where the person already is.
    "nagging": "You should do this now",
}


def _title(nudge: Nudge) -> str:
    if nudge.role == "waiting":
        # Addressed to the person who is owed it, so the subject is the other
        # person rather than the task.
        who = nudge.counterparty or "Someone"
        if nudge.reason == "escalation":
            return f"{who} has not replied"
        return f"Waiting on {who}"
    return _TITLES.get(nudge.reason, "Tok-Tok")


def _channel_for(nudge: Nudge) -> str:
    """Which channel this nudge arrives on, and therefore how loud it is.

    Only a firing task gets the alarm, and only an insistent one. Everything
    else — a deadline approaching, an escalation, a nudge for an unanswered
    question — is information rather than an interruption, and putting any of
    it on sixty seconds of alarm would teach somebody to turn the channel off.
    """
    if nudge.reason != "nagging":
        return OBLIGATION_CHANNEL
    return (
        NAGGING_ALARM_CHANNEL
        if nudge.importance in ("important", "medical")
        else OBLIGATION_CHANNEL
    )


def _body(nudge: Nudge) -> str:
    """The task, and when it is due, in that order.

    The task first because it is what identifies the thing; the deadline second
    because a person who recognises the task already knows roughly when it is.
    A notification body is read in about a second and the first few words are
    all of it.
    """
    if nudge.deadline_at is None:
        return nudge.task
    return f"{nudge.task} - {nudge.deadline_label}"


async def _deliver(nudges: list[Nudge], ctx: dict[str, Any]) -> dict[str, int]:
    """Send each nudge, in app and on the phone.

    Outside the sweep's transaction, deliberately: the rows are committed and
    the locks released before any network call, so a slow push vendor cannot
    hold obligations that requests are waiting to read. The same arrangement
    the reminder sweep uses, and the same reason.

    Everything here is best effort and nothing here is retried. A nudge that
    failed to send has already been recorded as sent — `reminder_count` moved
    and `next_reminder_at` was rescheduled inside the transaction — and the
    alternative is a sweep that redelivers the same nudge to everybody who did
    receive it the first time. The next scheduled nudge is the recovery.
    """
    sent = 0
    skipped = 0
    failed = 0

    emitter = _emitter()
    push = get_push_provider()
    redis: Redis = ctx["redis"]

    for nudge in nudges:
        if not nudge.notify_obligations:
            # Their decision, made in settings. Not a failure and not worth a
            # warning; counted so the log can say why a quiet sweep was quiet.
            skipped += 1
            continue

        try:
            await broadcast_obligation_due(
                emitter,
                user_id=nudge.user_id,
                obligation_id=nudge.obligation_id,
                kind=nudge.kind,
                state=nudge.state,
                task=nudge.task,
                deadline_at=nudge.deadline_at,
                deadline_label=nudge.deadline_label,
                role=nudge.role,
                reason=nudge.reason,
                counterparty=nudge.counterparty,
                # The sentence to read out, for a phone with the app open.
                #
                # Carried on the event rather than built on the device for the
                # same reason the push carries it: the wording and the
                # language are the server's, so a phone and a tab cannot
                # disagree about what this task is called — and the device's
                # only job is to say it.
                line=spoken_alert_line(
                    what=nudge.task,
                    kind="waiting" if nudge.role == "waiting" else "task",
                    language=nudge.language,
                    who=nudge.counterparty,
                ),
                language=nudge.language,
            )
        except Exception as exc:
            # An unreachable socket bus must not stop the push half, and must
            # not stop the rest of the batch.
            log.warning(
                "obligation.socket_failed",
                obligation_id=nudge.obligation_id,
                error=type(exc).__name__,
            )

        try:
            await _push_nudge(push, redis, nudge)
            sent += 1
        except Exception as exc:
            failed += 1
            log.warning(
                "obligation.push_failed",
                obligation_id=nudge.obligation_id,
                error=type(exc).__name__,
            )

    return {"sent": sent, "skipped": skipped, "failed": failed}


async def _push_nudge(provider: PushProvider, redis: Redis, nudge: Nudge) -> None:
    """Push to this person's devices, and only when they are not looking.

    Somebody with the app open has already been told: the socket event above
    put it on screen. A system notification arriving on top of that is the
    point at which an assistant becomes an irritation.

    `tag` is the obligation's id, so a row nudged twice — once as due soon,
    once as overdue — leaves one entry in the shade rather than two. Android
    replaces a notification sharing a tag; the second one is the current state
    of the same thing, not a new fact.

    Tokens the provider reports as permanently invalid are deleted, for the
    reason `prune` documents: a device that was uninstalled will never accept
    another notification, and keeping its token means paying for a call that
    cannot succeed on every future nudge.
    """
    if await presence.is_online(redis, nudge.user_id):
        return

    async with session_scope() as db:
        devices = (
            await db.execute(
                select(Device.push_token, Device.speaks_natively).where(
                    Device.user_id == nudge.user_id
                )
            )
        ).all()
        # Their own switch, checked here as well as in the sweep. The sweep
        # read it when the batch was resolved; a person who turned push off in
        # the seconds since should not be the last one to find out.
        quiet = await db.scalar(select(User.notify_push).where(User.id == nudge.user_id))

    tokens = [token for token, _ in devices]
    if not tokens or quiet is False:
        # No registered device, or push declined. The socket event is the whole
        # of delivery for this person, which is the normal case on web.
        return

    channel = _channel_for(nudge)
    data = {
        "type": "obligation",
        "obligation_id": nudge.obligation_id,
        "role": nudge.role,
        "reason": nudge.reason,
        "categoryId": OBLIGATION_CATEGORY,
    }

    # Whether this one is read aloud.
    #
    # Two conditions, and the second is the interesting one.
    #
    # **Their switch**, because "say things out loud" is one preference and
    # not one per feature.
    #
    # **Only on the ordinary channel.** An insistent task — important or
    # medical — is pushed to the reminder channel, which carries sixty
    # seconds of alarm, and that alarm *is* its audibility: it is what wakes
    # somebody at three in the morning about medication. Speaking over it is
    # noise, and ducking it to speak would trade a guarantee for a sentence.
    # So the loud ones keep the alarm and the ordinary ones get the voice,
    # which is also the split that matches what each is for.
    line = (
        spoken_alert_line(
            what=nudge.task,
            kind="waiting" if nudge.role == "waiting" else "task",
            language=nudge.language,
            who=nudge.counterparty,
        )
        # Their switch and their language came with the nudge: the sweep
        # resolved every recipient's preferences in one query, so there is
        # nothing to look up here.
        if nudge.speak_aloud and channel == OBLIGATION_CHANNEL
        else ""
    )

    invalid: list[str] = []
    # Split by what each phone can do, as the message path does: a phone that
    # will speak the line gets the chime, so the words do not arrive twice.
    for speaks in (False, True):
        theirs = [token for token, natively in devices if bool(natively) is speaks]
        if not theirs:
            continue
        speaking = speaks and bool(line)
        result = await provider.send(
            tokens=theirs,
            title=_title(nudge),
            body=_body(nudge),
            data=data,
            channel=channel_for(speaks=speaking, audible_channel=channel),
            tag=nudge.obligation_id,
        )
        invalid.extend(result.invalid_tokens)

        if speaking:
            # On top of a notification that is already audible, never instead
            # of one. See `send_spoken_push` for why this message cannot be
            # depended on and why its failures cost nothing.
            spoke = await send_spoken_push(
                provider,
                tokens=theirs,
                spoken=Spoken(line=line, language=nudge.language, clip=None),
                data=data,
            )
            log.info(
                "obligation.spoken",
                obligation_id=nudge.obligation_id,
                devices=len(theirs),
                delivered=spoke,
            )

    await prune(invalid)

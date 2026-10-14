"""Firing reminders.

A cron job, once a minute, doing the one thing the API cannot: noticing that
a time has arrived while nobody is looking. Everything else about reminders
happens in a request; this is the part that happens on its own.

Delivery has two halves and neither knows about the other:

- **In app** — a socket event into the owner's own room, so a browser or a
  phone that is open shows it immediately.
- **Push** — through the ``PushProvider`` from the registry, for the owner who
  is *not* connected. Which vendor that is never appears here; configure the
  stub and nothing is sent, configure Firebase and a closed app rings.

There is a third half, and it does not live on the server at all: the phone
schedules its own alarm for every future reminder, so one fires with no
network and no running app. Push covers what a device could not have known to
schedule — a reminder created on the web while the phone was asleep.

Both are best-effort. A reminder that fired is recorded as fired even if the
push call failed, because the alternative — leaving it un-fired so the sweep
retries — sends the same reminder repeatedly to every device that *did* get
it the first time.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import socketio
from redis.asyncio import Redis
from sqlalchemy import select

from toktok.config import get_settings
from toktok.core.ids import new_id
from toktok.db.models import AuditLog, Device
from toktok.db.session import session_scope
from toktok.logging import get_logger
from toktok.modules.reminders.service import ReminderService, due_reminders_query
from toktok.providers.interfaces import PushProvider
from toktok.providers.registry import get_push_provider
from toktok.realtime import presence
from toktok.realtime.broadcast import broadcast_reminder_due
from toktok_worker.tasks.push import prune

log = get_logger(__name__)

# How many reminders one pass will fire. A cap rather than "everything due":
# a backlog after downtime should drain over several passes instead of
# holding one transaction open across thousands of rows.
BATCH_SIZE = 200

# Every reminder in the batch is a separate notification, so the body is the
# title and nothing else. A reminder's title *is* its content.
PUSH_TITLE = "Reminder"

# The Android channel the app creates for reminders, at MAX importance so it
# is a heads-up banner with a sound rather than a silent line in the shade.
# Must match `CHANNELS.reminder` in apps/mobile/lib/alarms.ts.
# Must match `CHANNELS.reminder` in apps/mobile/lib/alarms.ts. A channel id
# the device has not created falls back to a silent default, which looks like
# push being broken rather than misaddressed — `test_channel_ids.py` compares
# the two.
#
# v3 because Android freezes a channel's settings at creation and ignores
# every later change. v2 rang with the system notification chime on the alarm
# stream; giving it a real alarm sound was impossible without a new id.
REMINDER_CHANNEL = "reminders-v3"

# The same notification, silent, for a phone that rings its own alarms.
#
# Must match `CHANNELS.reminderSilent` in apps/mobile/lib/alarms.ts.
#
# Why a second channel rather than quietening the first: a channel's sound
# freezes when the channel is created and no later change reaches it, so
# `reminders-v3` is sounding for ever on every phone that already has it. The
# only way to ship a different sound is a different id.
#
# Why silent at all. A phone with the native ringer has already scheduled its
# own exact alarm and will loop it from a foreground service until somebody
# presses Done. The pushed sound on `reminders-v3` is sixty seconds played by
# the *system*, which the app holds no handle on and cannot stop — so the two
# overlap, Done silences only the one the app owns, and the reminder appears
# to "stop after a fixed time instead of ringing until I act". That was the
# reported bug. This channel carries the notification and leaves the sound to
# the ringer.
#
# Addressed per device, from `Device.rings_natively`, because only the phone
# knows whether it has the ringer and the exact-alarm permission it needs.
REMINDER_SILENT_CHANNEL = "reminders-silent-v1"

# The notification category carrying Done and Snooze, so a pushed reminder
# offers the same two buttons as one the phone scheduled itself. Must match
# `CATEGORIES.reminder` in apps/mobile/lib/alarms.ts.
#
# Sent in `data` rather than as its own argument because that is the only
# channel to the client the push provider has: a `PushProvider` takes a title,
# a body, a channel, a tag and a bag of data, and adding a sixth parameter for
# one platform's convention would put an Android detail in the Protocol every
# vendor has to implement.
#
# Worth knowing before relying on it: expo's documentation specifies
# `categoryIdentifier` for *locally* scheduled notifications and says nothing
# about which key a remote one is read from, and there is an open issue about
# action buttons not appearing on Android when the app is in the background or
# killed (expo/expo#36282). So the local alarms are the path these buttons are
# known to work on, and this is the same intent expressed to the push path —
# unverified on a real device, and listed as such in the roadmap.
REMINDER_CATEGORY = "reminder-actions-v1"


def _emitter() -> socketio.AsyncRedisManager:
    """A write-only handle on the same Socket.IO bus the API serves.

    The worker has no HTTP server and no connected clients of its own. Going
    through the Redis manager is what lets it emit into a room whose sockets
    are attached to an entirely different process — which is the normal
    arrangement in anything but a single-container deployment.
    """
    return socketio.AsyncRedisManager(get_settings().redis_url, write_only=True)


async def sweep_due_reminders(ctx: dict[str, Any]) -> dict[str, Any]:
    """Fire everything whose time has come.

    Each reminder is taken under ``FOR UPDATE SKIP LOCKED`` so more than one
    worker can run this safely: two sweeps overlapping take disjoint sets
    rather than both delivering the same reminder.
    """
    now = dt.datetime.now(dt.UTC)
    fired = 0
    failed = 0

    # One transaction for the batch. The lock is held for its duration, which
    # is why BATCH_SIZE is bounded — and why the push calls happen after the
    # rows are updated rather than inside the loop that holds them.
    dispatched: list[tuple[str, str, str, dt.datetime, str, bool]] = []

    async with session_scope() as db:
        rows = (await db.execute(due_reminders_query(now=now, limit=BATCH_SIZE))).scalars().all()

        for reminder in rows:
            rule = ReminderService.rule_of(reminder)
            fired_at = reminder.due_at

            reminder.last_fired_at = now
            reminder.fire_count += 1
            # A snooze has been honoured once it fires; the reminder is back
            # on its own schedule from here.
            reminder.snoozed_from = None

            if rule is not None:
                # Next occurrence *after now*, not after the one that just
                # fired. A worker that was down for a week must not deliver a
                # week of missed daily reminders on the way back up.
                reminder.due_at = ReminderService.next_after(reminder, after=now)
            # A one-off stays `pending` with its time in the past. It is done
            # being delivered — the `last_fired_at` guard in the sweep query
            # is what prevents a second firing — but it stays on the list so
            # the user can still complete or snooze it, which is what people
            # expect of a reminder they have not dealt with yet.

            db.add(
                AuditLog(
                    id=new_id(),
                    actor_id=reminder.user_id,
                    action="reminders.fired",
                    target_type="reminder",
                    target_id=reminder.id,
                    meta={
                        "title": reminder.title,
                        "fired_at": fired_at.isoformat(),
                        "recurring": rule is not None,
                        "next_due_at": reminder.due_at.isoformat() if rule else None,
                        "fire_count": reminder.fire_count,
                    },
                )
            )

            dispatched.append(
                (
                    reminder.user_id,
                    reminder.id,
                    reminder.title,
                    fired_at,
                    ReminderService.describe_due(fired_at, reminder.timezone),
                    rule is not None,
                )
            )

    # Outside the transaction: the rows are committed and released before any
    # network call, so a slow push provider cannot hold locks on reminders
    # that other requests want to read.
    if dispatched:
        emitter = _emitter()
        push = get_push_provider()
        redis: Redis = ctx["redis"]

        for user_id, reminder_id, title, due_at, due_label, recurring in dispatched:
            try:
                await broadcast_reminder_due(
                    emitter,
                    user_id=user_id,
                    reminder_id=reminder_id,
                    title=title,
                    due_at=due_at,
                    due_label=due_label,
                    recurring=recurring,
                )
            except Exception as exc:
                # An unreachable socket bus must not stop the push half, and
                # must not stop the rest of the batch.
                log.warning(
                    "reminders.socket_failed", reminder_id=reminder_id, error=type(exc).__name__
                )

            try:
                await _push(
                    push,
                    redis,
                    user_id=user_id,
                    reminder_id=reminder_id,
                    title=title,
                    due_label=due_label,
                )
                fired += 1
            except Exception as exc:
                failed += 1
                log.warning(
                    "reminders.push_failed", reminder_id=reminder_id, error=type(exc).__name__
                )

    if dispatched:
        log.info("reminders.swept", fired=fired, failed=failed, batch=len(dispatched))
    return {"fired": fired, "failed": failed, "batch": len(dispatched)}


async def _push(
    provider: PushProvider,
    redis: Redis,
    *,
    user_id: str,
    reminder_id: str,
    title: str,
    due_label: str,
) -> None:
    """Send to this user's registered devices, and prune the dead ones.

    Only when they are not connected. Someone with the app open has already
    been told twice — the socket event above put a banner on screen, and the
    phone's own alarm is ringing — and a system notification arriving as the
    third would be the point at which a reminder becomes an irritation.

    ``tag`` is the reminder's own id, deliberately matching the identifier the
    phone schedules its local alarm under. Android replaces a notification
    that shares a tag rather than stacking it, so a reminder that both fires
    locally and arrives over the network leaves one entry in the shade instead
    of two.

    They used to make a sound each where they overlapped, recorded here as
    "the accepted cost of the alarm being the thing that works with no network
    at all". It stopped being acceptable when the local alarm became one that
    loops until somebody deals with it: the pushed sixty seconds is played by
    the system and cannot be stopped, so Done silenced the half the app owned
    and the other half ran on. Hence the channel split below — the sound
    belongs to whichever side can also stop it.

    Tokens the provider reports as permanently invalid are deleted rather than
    retried — a device that was uninstalled will never accept another
    notification, and keeping its token means every future reminder pays for a
    call that cannot succeed.
    """
    if await presence.is_online(redis, user_id):
        return

    async with session_scope() as db:
        rows = (
            await db.execute(
                select(Device.push_token, Device.rings_natively).where(Device.user_id == user_id)
            )
        ).all()

    if not rows:
        # No registered device. The socket event above is the whole of
        # delivery for this user, which is the normal case on web.
        return

    # Split by what the device can do with the sound, because the channel is
    # the only way to say it and the channel is chosen here. A phone that
    # rings its own alarm gets the notification without one; everything else
    # gets the sounding channel it has always had.
    #
    # Two sends rather than one, and the cost is one extra provider call for a
    # user holding both kinds of device — which is the uncommon case, and is
    # cheaper than the alternative of picking one channel for everybody and
    # being wrong for half of them.
    by_channel: dict[str, list[str]] = {}
    for token, natively in rows:
        channel = REMINDER_SILENT_CHANNEL if natively else REMINDER_CHANNEL
        by_channel.setdefault(channel, []).append(token)

    invalid: list[str] = []
    for channel, tokens in by_channel.items():
        result = await provider.send(
            tokens=tokens,
            title=PUSH_TITLE,
            body=title,
            # Enough for the client to open straight to the reminder rather
            # than to a list the user then has to search. `due_label` is the
            # server's own phrasing of the time, so a client that shows it
            # does not have to re-derive "Today at 5:30 PM" in the user's zone.
            data={
                "type": "reminder",
                # Snake case here, camel case in the local alarm's own payload
                # (`REMINDER_ID` in apps/mobile/lib/alarms.ts). The two were
                # written at different times and both are in the wild on
                # installed builds, so the action handler reads either rather
                # than this renaming one and breaking the other.
                "reminder_id": reminder_id,
                "due_label": due_label,
                "categoryId": REMINDER_CATEGORY,
                # So a client that *is* running can start its own ringer from
                # the push, for a reminder it never had a local alarm for.
                # Advisory: the channel above is what decides the sound, and
                # this only matters on a phone with JavaScript alive.
                "ring": "native" if channel == REMINDER_SILENT_CHANNEL else "channel",
            },
            channel=channel,
            # A reminder is not a message. It stays until Done or Snooze.
            sticky=True,
            tag=reminder_id,
        )
        invalid.extend(result.invalid_tokens)

    await prune(invalid)

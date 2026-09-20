"""Firing reminders.

A cron job, once a minute, doing the one thing the API cannot: noticing that
a time has arrived while nobody is looking. Everything else about reminders
happens in a request; this is the part that happens on its own.

Delivery has two halves and neither knows about the other:

- **In app** — a socket event into the owner's own room, so a browser or a
  phone that is open shows it immediately.
- **Push** — through the existing ``PushProvider`` from the registry. That is
  the stub today, which reports success without sending anything. When a real
  driver is configured nothing in this file changes, which is the whole point
  of putting it behind the protocol rather than calling a vendor here.

Both are best-effort. A reminder that fired is recorded as fired even if the
push call failed, because the alternative — leaving it un-fired so the sweep
retries — sends the same reminder repeatedly to every device that *did* get
it the first time.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import socketio
from sqlalchemy import select

from toktok.config import get_settings
from toktok.core.ids import new_id
from toktok.db.models import AuditLog, Device
from toktok.db.session import session_scope
from toktok.logging import get_logger
from toktok.modules.reminders.service import ReminderService, due_reminders_query
from toktok.providers.interfaces import PushProvider
from toktok.providers.registry import get_push_provider
from toktok.realtime.broadcast import broadcast_reminder_due

log = get_logger(__name__)

# How many reminders one pass will fire. A cap rather than "everything due":
# a backlog after downtime should drain over several passes instead of
# holding one transaction open across thousands of rows.
BATCH_SIZE = 200

# Every reminder in the batch is a separate notification, so the body is the
# title and nothing else. A reminder's title *is* its content.
PUSH_TITLE = "Reminder"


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
                await _push(push, user_id=user_id, reminder_id=reminder_id, title=title)
                fired += 1
            except Exception as exc:
                failed += 1
                log.warning(
                    "reminders.push_failed", reminder_id=reminder_id, error=type(exc).__name__
                )

    if dispatched:
        log.info("reminders.swept", fired=fired, failed=failed, batch=len(dispatched))
    return {"fired": fired, "failed": failed, "batch": len(dispatched)}


async def _push(provider: PushProvider, *, user_id: str, reminder_id: str, title: str) -> None:
    """Send to this user's registered devices, and prune the dead ones.

    Tokens the provider reports as permanently invalid are deleted rather
    than retried — a device that was uninstalled will never accept another
    notification, and keeping its token means every future reminder pays for
    a call that cannot succeed.
    """
    async with session_scope() as db:
        tokens = list(
            (await db.scalars(select(Device.push_token).where(Device.user_id == user_id))).all()
        )

    if not tokens:
        # No registered device. The socket event above is the whole of
        # delivery for this user, which is the normal case on web.
        return

    result = await provider.send(
        tokens=tokens,
        title=PUSH_TITLE,
        body=title,
        # Enough for the client to open straight to the reminder rather than
        # to a list the user then has to search.
        data={"type": "reminder", "reminder_id": reminder_id},
    )

    if result.invalid_tokens:
        async with session_scope() as db:
            stale = (
                await db.scalars(
                    select(Device).where(
                        Device.user_id == user_id,
                        Device.push_token.in_(result.invalid_tokens),
                    )
                )
            ).all()
            for device in stale:
                await db.delete(device)
        log.info("reminders.pruned_devices", user_id=user_id, count=len(result.invalid_tokens))

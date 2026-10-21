"""Recording why a message made a sound, or did not.

## Why a recorder rather than log lines

`push_message` already logs. Those lines answer "what did the worker do"
and they are the wrong shape for the question people actually ask, which is
"why was *this* message silent for *me*". A log line is per job and holds
totals; the answer is per person and holds a path.

The path has six places to fail: the classifier, the announcement decision,
the presence check, the channel the push named, the provider's answer, and
whatever the phone did when it arrived. Five of those have failed in this
project, three of them more than once, and every investigation began by
plugging a phone into a laptop because none of them left a trace.

So this accumulates a row per recipient as the job walks the path, and writes
them in one statement at the end.

## One row per person, not per device

The interesting failures are per person — their app was open and somebody
else's was not, their phone asked for a hidden channel, theirs was the
announcement that got a `speak` push. Somebody with two phones gets one row
whose `push_detail` says how many of their devices took it; splitting by
device would make the common case harder to read for a case nobody is in.

## It never holds the message

The log says a notification went out on a named channel, not what it said.
The thread already holds the words, and a diagnostic table is a bad place for
a second copy of everybody's messages.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from toktok.core.ids import new_id
from toktok.db.models import NotificationDelivery
from toktok.logging import get_logger

log = get_logger(__name__)

#: How long a delivery stays in the log.
#:
#: Long enough to answer "what happened last week", short enough that the
#: table is never the largest thing in the database. A diagnostic log that
#: grows for ever becomes a cost nobody chose.
RETENTION = dt.timedelta(days=14)


@dataclass
class Entry:
    """One person's path for one message."""

    recipient_id: str
    route: str = "none"
    category: str | None = None
    addressed: bool = False
    announced: bool = False
    classified_at: dt.datetime | None = None
    push_channel: str | None = None
    push_sent_at: dt.datetime | None = None
    push_ok: bool | None = None
    push_detail: str | None = None
    speak_sent_at: dt.datetime | None = None
    speak_ok: bool | None = None
    speak_detail: str | None = None


@dataclass
class DeliveryLog:
    """What happened to one message, per person it was for."""

    message_id: str
    entries: dict[str, Entry] = field(default_factory=dict)

    def _entry(self, recipient_id: str) -> Entry:
        if recipient_id not in self.entries:
            self.entries[recipient_id] = Entry(recipient_id=recipient_id)
        return self.entries[recipient_id]

    def decided(
        self,
        recipient_id: str,
        *,
        route: str,
        category: str | None,
        addressed: bool,
        announced: bool,
        classified_at: dt.datetime | None,
    ) -> None:
        """What the job worked out before sending anything."""
        entry = self._entry(recipient_id)
        entry.route = route
        entry.category = category
        entry.addressed = addressed
        entry.announced = announced
        entry.classified_at = classified_at

    def pushed(
        self,
        recipient_id: str,
        *,
        channel: str | None,
        delivered: int,
        attempted: int,
        invalid: int,
        at: dt.datetime,
    ) -> None:
        """A visible notification was attempted for this person."""
        entry = self._entry(recipient_id)
        entry.push_channel = channel
        entry.push_sent_at = at
        entry.push_ok = delivered > 0
        entry.push_detail = _detail(delivered, attempted, invalid)

    def spoke(
        self,
        recipient_id: str,
        *,
        delivered: int,
        attempted: int,
        invalid: int,
        at: dt.datetime,
    ) -> None:
        """The data-only push that wakes the native speaker was attempted.

        Unreliable by design — Firebase demotes high-priority messages that
        never draw a notification, and Samsung drops them for a sleeping app —
        so a failure here is information rather than a fault. The clip on the
        channel above has already made the sound.
        """
        entry = self._entry(recipient_id)
        entry.speak_sent_at = at
        entry.speak_ok = delivered > 0
        entry.speak_detail = _detail(delivered, attempted, invalid)

    async def write(self, db: AsyncSession) -> int:
        """Store the rows, and trim what has aged out.

        The trim is here rather than in a sweep of its own because this is
        the only thing that writes to the table, and a retention rule beside
        the writer is one somebody reading the writer can see. It is a single
        indexed `DELETE` that matches nothing on almost every call.
        """
        if not self.entries:
            return 0

        now = dt.datetime.now(dt.UTC)
        for entry in self.entries.values():
            db.add(
                NotificationDelivery(
                    id=new_id(),
                    message_id=self.message_id,
                    recipient_id=entry.recipient_id,
                    category=entry.category,
                    addressed=entry.addressed,
                    announced=entry.announced,
                    classified_at=entry.classified_at,
                    route=entry.route,
                    push_channel=entry.push_channel,
                    push_sent_at=entry.push_sent_at,
                    push_ok=entry.push_ok,
                    push_detail=entry.push_detail,
                    speak_sent_at=entry.speak_sent_at,
                    speak_ok=entry.speak_ok,
                    speak_detail=entry.speak_detail,
                )
            )
        await db.flush()

        from sqlalchemy import delete

        await db.execute(
            delete(NotificationDelivery).where(NotificationDelivery.created_at < now - RETENTION)
        )
        return len(self.entries)


def _detail(delivered: int, attempted: int, invalid: int) -> str:
    """The provider's outcome in a sentence somebody can act on.

    "0 of 1 devices, 1 token rejected" is a sign-out or a reinstall. "0 of 1
    devices" with nothing rejected is a provider that failed the call, which
    is a retry. Those are different problems and a bare `false` loses the
    difference — which is the whole reason this column is not a boolean.
    """
    parts = [f"{delivered} of {attempted} device{'s' if attempted != 1 else ''}"]
    if invalid:
        parts.append(f"{invalid} token{'s' if invalid != 1 else ''} rejected")
    return ", ".join(parts)


def summarise(entries: dict[str, Entry]) -> dict[str, Any]:
    """Totals for the job's own log line, so the two cannot disagree."""
    return {
        "logged": len(entries),
        "pushed": sum(1 for e in entries.values() if e.push_ok),
        "push_failed": sum(1 for e in entries.values() if e.push_ok is False),
        "spoke_pushed": sum(1 for e in entries.values() if e.speak_ok),
    }

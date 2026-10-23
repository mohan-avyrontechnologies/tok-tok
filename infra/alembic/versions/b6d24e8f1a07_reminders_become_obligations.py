"""Reminders become obligations

Item 7, stage 5. The facade has been live since stage 4b: new reminders are
written as obligations and reads are a union of the two tables. This moves
the rows that were already there, which is what lets the union — and
eventually the old table — go away.

## What moves, and what does not

Only reminders with no `source_message_id`. Those are the ones somebody set
for themselves, which is exactly the set `/v1/reminders` creates and shows.
The rest belong to the old assist engine reading chat messages; they are
already excluded from the merged views, because they are the same
commitments the obligation engine records and showing both would show one
promise twice. Moving them would mean deciding what to do about that
duplication in the middle of a storage change, so stage 7 retires that
engine and its rows together.

That split is also what makes the dry-run checkable: the set of rows this
surface can see is identical before and after.

## The ids are kept

Deliberately, and it is the most important line in the file. Phones hold
reminder ids — in scheduled local notifications, in alarm state, in whatever
the Notes screen has in memory — and a notification payload carries one.
Fresh ids would orphan every one of those: alarms that no longer match a
row, a tap that opens nothing. `new_id()` produces both, so the shapes are
identical and the primary key fails loudly on the collision that will not
happen.

## Nothing is deleted

The `reminders` rows stay exactly as they are. This migration only inserts,
so rolling back is dropping what it added rather than restoring what it
removed — and for the window between this and stage 7 the old rows are a
verbatim copy of where every obligation came from. `source_id` points back
at the reminder it was made from, so any row can be checked against its
origin by hand.

## The mappings

`pending` becomes `promised`, which is what the facade creates: a thing the
owner committed to, with a time they chose. `paused` keeps that state and
sets `paused_at`, because a hold is a column and not a state — see stage 3.
`cancelled` and `completed` map to themselves.

`trigger` is `time`: the deadline is the moment it speaks. `next_reminder_at`
is that same instant for anything live, because a reminder speaks at its
moment and not before it (stage 4c) — and because `next_reminder_at` is what
the sweep looks at, so a null there is a reminder that never goes off again.
Held and finished rows get null, which is what both of those mean.

`source_transcript` goes to `evidence`: for a reminder somebody spoke, the
words it came from are the evidence for it, and that column already means
exactly that.

Revision ID: b6d24e8f1a07
Revises: a3f98b27c054
"""

from __future__ import annotations

import datetime as dt
import hashlib
import re

import sqlalchemy as sa
from alembic import op

revision = "b6d24e8f1a07"
down_revision = "a3f98b27c054"
branch_labels = None
depends_on = None

_NOISE = re.compile(r"[^a-z0-9 ]+")


def task_key(task: str) -> str:
    """A copy of `obligations.service.task_key`, on purpose.

    A migration has to keep doing what it did on the day it ran. Importing
    the application's version would mean this file's behaviour changing
    whenever that function is tuned, and a dedupe key that changes
    retroactively makes rows that were distinct collide.
    """
    tidy = _NOISE.sub(" ", task.casefold()).strip()
    tidy = " ".join(tidy.split())
    return hashlib.blake2s(tidy.encode(), digest_size=8).hexdigest()


#: What each reminder status becomes.
STATE_FOR_STATUS = {
    "pending": "promised",
    # Held is not a state. The row keeps the state it had and `paused_at`
    # records the hold, so there is something to resume to.
    "paused": "promised",
    "completed": "completed",
    "cancelled": "cancelled",
}

SELECT_REMINDERS = sa.text(
    """
    SELECT r.id, r.user_id, r.title, r.due_at, r.timezone, r.status, r.type,
           r.deleted_at, r.freq, r.interval, r.by_weekday, r.by_monthday,
           r.at_hour, r.at_minute, r.place_id, r.geofence_trigger,
           r.last_fired_at, r.fire_count, r.completed_at, r.source,
           r.source_transcript, r.language, r.created_at, r.updated_at
    FROM reminders r
    WHERE r.source_message_id IS NULL
      AND NOT EXISTS (SELECT 1 FROM obligations o WHERE o.id = r.id)
    """
)

INSERT_OBLIGATION = sa.text(
    """
    INSERT INTO obligations (
        id, kind, state, task, task_key, assigner_id, owner_id, waiting_ids,
        source_kind, source_id, conversation_id, evidence, confidence,
        deadline_at, deadline_text, timezone, accepted_at, completed_at,
        closed_at, deleted_at, importance, trigger, place_id, place_text,
        snoozed_until, nag_count, last_nag_at, paused_at, next_reminder_at,
        reminder_count, escalated_at, awaiting_exit, auto_created_at,
        reminder_type, source, language, fire_count,
        freq, interval, by_weekday, by_monthday, at_hour, at_minute,
        created_at, updated_at
    ) VALUES (
        :id, 'promise', :state, :task, :task_key, NULL, :owner_id, '{}',
        'reminder', :source_id, NULL, :evidence, 1.0,
        :deadline_at, NULL, :timezone, :accepted_at, :completed_at,
        :closed_at, :deleted_at, 'normal', :trigger, :place_id, NULL,
        NULL, 0, :last_nag_at, :paused_at, :next_reminder_at,
        0, NULL, false, NULL,
        :reminder_type, :source, :language, :fire_count,
        :freq, :interval, :by_weekday, :by_monthday, :at_hour, :at_minute,
        :created_at, :updated_at
    )
    """
)


def upgrade() -> None:
    connection = op.get_bind()
    rows = connection.execute(SELECT_REMINDERS).mappings().all()

    moved = 0
    for row in rows:
        status = row["status"]
        state = STATE_FOR_STATUS.get(status)
        if state is None:
            # A status this migration does not know about. Skipped rather
            # than guessed at: an unmapped status becoming `promised` would
            # resurrect something, and leaving the row where it is loses
            # nothing — the old table is still being read.
            continue

        live = status in ("pending", "paused")
        place_trigger = row["geofence_trigger"] if row["place_id"] else None
        trigger = place_trigger if place_trigger in ("arrive", "leave") else "time"
        # A place reminder's `due_at` was a far-future placeholder, never a
        # deadline — the row was fired by a crossing. Carrying it across as a
        # deadline would put a date on something that never had one.
        deadline_at = None if trigger != "time" else row["due_at"]

        connection.execute(
            INSERT_OBLIGATION,
            {
                "id": row["id"],
                "state": state,
                "task": row["title"],
                "task_key": task_key(row["title"]),
                "owner_id": row["user_id"],
                "source_id": row["id"],
                "evidence": row["source_transcript"],
                "deadline_at": deadline_at,
                "timezone": row["timezone"],
                # Somebody set this for themselves, so they agreed to it the
                # moment it existed.
                "accepted_at": row["created_at"],
                "completed_at": row["completed_at"],
                "closed_at": (row["completed_at"] or row["updated_at"] if not live else None),
                "deleted_at": row["deleted_at"],
                "trigger": trigger,
                "place_id": row["place_id"],
                "last_nag_at": row["last_fired_at"],
                # When the hold went on is not recorded on a reminder —
                # `paused` is only a status. `updated_at` is the closest true
                # thing: the hold was the last change to the row.
                "paused_at": row["updated_at"] if status == "paused" else None,
                "next_reminder_at": (
                    deadline_at if status == "pending" and deadline_at is not None else None
                ),
                "reminder_type": row["type"],
                "source": row["source"],
                "language": row["language"],
                "fire_count": row["fire_count"],
                "freq": row["freq"],
                "interval": row["interval"] or 1,
                "by_weekday": row["by_weekday"] or [],
                "by_monthday": row["by_monthday"],
                "at_hour": row["at_hour"] if row["at_hour"] is not None else 9,
                "at_minute": row["at_minute"] if row["at_minute"] is not None else 0,
                "created_at": row["created_at"],
                "updated_at": row["updated_at"] or dt.datetime.now(dt.UTC),
            },
        )
        moved += 1

    # Said out loud into the migration output, which is the only place a
    # deploy's migration step is visible. A data migration that reports
    # nothing leaves "did it run, and over how many rows" unanswerable
    # afterwards. `print` rather than a logger because alembic's own output
    # is what gets captured in the deploy log.
    print(  # noqa: T201
        f"reminders -> obligations: {moved} moved, {len(rows) - moved} skipped"
    )


def downgrade() -> None:
    # Only what this migration inserted. `source_kind = 'reminder'` is not
    # enough on its own — the facade has been creating rows with that source
    # since stage 4b and those were never reminders in the old table. The
    # join is what distinguishes them: a migrated row's `source_id` is the id
    # of the reminder it came from.
    op.execute(
        """
        DELETE FROM obligations o
        WHERE o.source_kind = 'reminder'
          AND EXISTS (SELECT 1 FROM reminders r WHERE r.id = o.source_id)
        """
    )

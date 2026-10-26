"""A migration must not make anything speak

Item 7, stage 5a, and a correction to the one before it.

`b6d24e8f1a07` gave every live migrated reminder `next_reminder_at =
deadline_at`, which is right for a reminder that has not gone off yet and
wrong for one that already has. Eight of the twenty-eight rows in production
were overdue and had fired weeks ago: still `pending`, sitting in the Overdue
bucket, deliberately silent. The old sweep kept them quiet with a
`last_fired_at >= due_at` clause — "a one-off stays pending after it fires,
on purpose, so it can still be snoozed or completed", and comparing against
the moment it fired is what stops it firing every minute afterwards.

Handing those rows a reminder time in the past woke all eight at once. The
sweep moved them to `nagging` and started the chase. Nothing reached anybody
— none of the five accounts has a registered device, so the nudges went to
empty rooms — but that is luck, not design. On an account with a phone
attached it would have been eight notifications about things from September.

So the rule this file is named for: a data migration may change where a row
lives and must not change whether it speaks. Anything else is a storage
change that notifies people.

## Why a second migration rather than an edit to the first

`b6d24e8f1a07` has run in production. Editing an applied migration leaves
the file disagreeing with the history that actually happened, and the next
person reading it would be looking at something that never ran. So the
correction is its own revision, which also means a database migrating for
the first time gets the insert and the fix in one upgrade.

## What it touches, and what it deliberately does not

Only rows the previous migration woke and that nobody has acted on since:
migrated, still `source_kind='reminder'`, whose source reminder was
`pending` and had already fired, and whose chase has not yet counted a
single nag. A row somebody has snoozed, completed or been nagged about is
left exactly as it is — undoing a person's own action to tidy up after a
migration would be worse than the bug.

They go back to `promised` with nothing scheduled, which is the state they
were in before: outstanding, visible under Overdue, silent, still
completable. Not `accepted`, because these were promises to oneself with a
time the owner chose, and that is what the facade creates.

Deleted rows get their schedule cleared too. A row nobody can see should not
be carrying a reminder time — the sweep already excludes it, so this is the
second lock on the same door, and it is what `facade.delete` does for every
deletion from now on.

Revision ID: c7e35a91d268
Revises: b6d24e8f1a07
"""

from __future__ import annotations

from alembic import op

revision = "c7e35a91d268"
down_revision = "b6d24e8f1a07"
branch_labels = None
depends_on = None

#: Put back the rows the previous migration woke.
#:
#: `nag_count = 0` is the "nobody has acted on it" test. The trigger firing
#: does not increment it — the first nag does — so a row that has only been
#: woken still reads zero, and one that has actually been chased does not.
QUIETEN_THE_WOKEN = """
    UPDATE obligations o
       SET state = 'promised',
           next_reminder_at = NULL,
           updated_at = now()
     FROM reminders r
    WHERE r.id = o.id
      AND o.source_kind = 'reminder'
      AND o.deleted_at IS NULL
      AND o.state IN ('nagging', 'overdue')
      AND o.nag_count = 0
      AND r.status = 'pending'
      AND r.last_fired_at IS NOT NULL
      AND r.last_fired_at >= r.due_at
"""

#: And the ones that should never have been armed in the first place: a
#: reminder that had already fired, whichever state it is in now.
DISARM_WHAT_ALREADY_FIRED = """
    UPDATE obligations o
       SET next_reminder_at = NULL
     FROM reminders r
    WHERE r.id = o.id
      AND o.source_kind = 'reminder'
      AND o.next_reminder_at IS NOT NULL
      AND r.last_fired_at IS NOT NULL
      AND r.last_fired_at >= r.due_at
"""

#: Nothing scheduled for a row nobody can see.
DISARM_THE_DELETED = """
    UPDATE obligations
       SET next_reminder_at = NULL
     WHERE source_kind = 'reminder'
       AND deleted_at IS NOT NULL
       AND next_reminder_at IS NOT NULL
"""


def upgrade() -> None:
    connection = op.get_bind()
    woken = connection.exec_driver_sql(QUIETEN_THE_WOKEN).rowcount
    armed = connection.exec_driver_sql(DISARM_WHAT_ALREADY_FIRED).rowcount
    deleted = connection.exec_driver_sql(DISARM_THE_DELETED).rowcount
    print(  # noqa: T201
        f"quietened: {woken} put back to promised, "
        f"{armed} disarmed, {deleted} deleted rows unscheduled"
    )


def downgrade() -> None:
    """Nothing.

    There is no honest inverse. Re-arming these rows would mean deciding to
    notify somebody about a September reminder, which is the bug this exists
    to undo — and the state it restored is the one they were in before the
    migration that disturbed them, so there is nothing lost to put back.
    """

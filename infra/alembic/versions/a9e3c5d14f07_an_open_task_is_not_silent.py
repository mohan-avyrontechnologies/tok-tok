"""An open task is not silent

A task with no time on it and no place attached said nothing, ever. The
reasoning in `schedule_for` was that an agreement with no "by when" has
nothing to remind about and inventing a deadline would be inventing a fact
about the work — right about the deadline, wrong about the reminder. "Call
the bank" is a thing somebody asked to be reminded of, and saying nothing
decided on their behalf that they did not mean it.

So such a task now starts asking after a delay the person chooses, and then
keeps asking on the ordinary nag interval — fifteen minutes, five for
important and medical — until it is done or snoozed. Nothing is written to
`deadline_at`: it never goes overdue and is never described as due at a time
nobody said.

## The column

`users.open_task_reminders`, one of four values, defaulting to `after_1h`.

Not `immediately`, and that is the one judgement call here. A meeting produces
four action items in one go, so immediately means four notifications while
people are still standing up from the table, about work they have just
finished discussing — the fastest possible way to make somebody turn tasks
off altogether. An hour later they are at a desk.

`when_i_ask` is the old behaviour, kept as a choice. An assistant with no off
switch gets muted wholesale, and somebody who works from the list rather than
from notifications should be able to say so.

## Waking what is already asleep

The backfill is the point of this migration, not the column.

Every task already in the database with no deadline, no place and no
`next_reminder_at` is one of these — silent, and silent for ever without
this. The column alone would fix only tasks created after the deploy, which
would leave the existing ones as a permanent quiet exception that nobody
could explain.

Scheduled from `now()` rather than from `created_at`, deliberately. A task
recorded three weeks ago would otherwise have a reminder time long past, and
the sweep would deliver it the instant it ran — so the deploy itself would
produce a burst of notifications about old work. An hour from the deploy is
the same promise the setting makes to a new task.

Only `accepted` and `promised`. `suggested` is waiting on somebody's answer
and must stay quiet; terminal rows are finished; and `nagging` already has a
schedule of its own, which this must not overwrite.

Revision ID: a9e3c5d14f07
Revises: f2b6d04a71e9
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a9e3c5d14f07"
down_revision = "f2b6d04a71e9"
branch_labels = None
depends_on = None


#: The tasks that were silent, given the delay the default promises.
#:
#: `trigger = 'none'` and `place_id IS NULL` together, rather than either
#: alone: a row with a place trigger is reminded by a doorway and starting a
#: timer beside it would fire at a desk about somewhere the person had not
#: been. Both checked because the two can disagree — a place can be deleted
#: out from under a trigger, which leaves `trigger = 'arrive'` with no place
#: and is a task that can never fire.
#:
#: `next_reminder_at IS NULL` keeps this off anything already scheduled.
WAKE = """
    UPDATE obligations
       SET next_reminder_at = now() + interval '1 hour'
     WHERE deadline_at IS NULL
       AND next_reminder_at IS NULL
       AND trigger = 'none'
       AND place_id IS NULL
       AND deleted_at IS NULL
       AND state IN ('accepted', 'promised')
"""


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "open_task_reminders",
            sa.String(length=16),
            nullable=False,
            server_default="after_1h",
        ),
    )
    op.create_check_constraint(
        "open_task_reminders_known",
        "users",
        "open_task_reminders IN ('immediately', 'after_1h', 'after_4h', 'when_i_ask')",
    )

    woken = op.get_bind().exec_driver_sql(WAKE).rowcount
    print(f"open tasks: {woken} will start asking an hour from now")  # noqa: T201


def downgrade() -> None:
    """The column goes; the schedules stay.

    Dropping the column returns the setting to not existing, and `Policy`'s
    own default then applies to new rows — so a downgraded deploy still
    reminds, which is the right direction to fail in.

    The backfilled `next_reminder_at` values are deliberately left. By the
    time anybody runs this, some of those tasks will have been snoozed, done
    or rescheduled, and there is no way to tell a value this migration wrote
    from one a person's own action produced. Clearing them all would silence
    tasks somebody is actively being reminded about; leaving them costs a
    reminder on work that is still outstanding, which is what the row is for.
    """
    op.drop_constraint("ck_users_open_task_reminders_known", "users", type_="check")
    op.drop_column("users", "open_task_reminders")

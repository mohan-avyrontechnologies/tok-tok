"""Soft delete for tasks and reminders

A row somebody deletes from their list has to disappear from every view and
never nag again — and still exist, because three things depend on it existing.

**The audit trail.** "Why did this stop reminding me" has an answer, and
`obligation_events` points at a row that has to still be there to resolve.

**Deduplication.** `ux_obligations_source_owner_task` is what stops a replayed
worker job or a re-read recording producing a second copy of the same task.
It spans every row in the table, so a deleted one still blocks a duplicate —
which is the behaviour wanted here: deleting a suggestion extracted from a
recording should not mean the next pass over that recording offers it again.

**History.** A deleted completed task was still completed. That is a fact
about what somebody did, and a product that loses it to a tidy-up is a
product whose record of your own work cannot be trusted.

## Why a timestamp and not a state

`Obligation.state` is the state machine's vocabulary, and `deleted` is not a
state the machine passes through — it is orthogonal to every one of them. A
deleted overdue task is still overdue; a deleted completed one is still
completed. The same argument applies to `Reminder.status`.

A timestamp also records *when*, which the audit trail wants and a boolean
throws away.

Revision ID: b93f7a2c15d8
Revises: a81c5e6b3f04
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b93f7a2c15d8"
down_revision = "a81c5e6b3f04"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "obligations", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "reminders", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True)
    )

    # Partial indexes, because every query that matters asks for the rows that
    # are *not* deleted and that is nearly all of them. A full index on a
    # column which is null for 99% of rows is write cost for nothing; a
    # partial one is small, and it is what the planner can use for the two
    # sweeps — which are the only unbounded scans in the product.
    op.create_index(
        "ix_obligations_live_due",
        "obligations",
        ["next_reminder_at"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_reminders_live_due",
        "reminders",
        ["due_at"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_reminders_live_due", table_name="reminders")
    op.drop_index("ix_obligations_live_due", table_name="obligations")
    op.drop_column("reminders", "deleted_at")
    op.drop_column("obligations", "deleted_at")

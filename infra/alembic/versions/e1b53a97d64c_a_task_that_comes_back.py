"""A task that comes back

Item 7 is the merge of `reminders` into `obligations`: two tables for one
idea, with separate sweeps, separate notification paths, and a view that
stitches them together for the client. The seam has produced three bugs in a
week, and everything newer lands on the obligation side.

Two things stand in the way, and this is the first. A reminder can repeat —
daily, weekly, monthly, at an hour, on given weekdays or a day of the month —
and an obligation has nowhere to put that. Worse, `completed` is in the
obligation state machine's TERMINAL set, so the obvious reading of "tick off
Monday's standup" ends the series. That is the most common way a recurring
task disappears without anybody asking it to, and here it would have been
the default rather than a bug to introduce.

So: the same six columns the reminders table carries, named identically on
purpose. When the rows move across in stage 5 the migration is a
column-for-column copy that anybody can read and check, instead of a
translation — and a translation is exactly where a repeat rule would quietly
change meaning.

`deadline_at` keeps its meaning and holds the **next** occurrence rather
than a list of future ones, the same arrangement reminders already use: the
sweep stays one indexed range scan however many things recur for ever, and
editing a repeat touches one row. The arithmetic is not copied at all —
`core/reminders.next_occurrence` is already free of the database, so both
tables walk occurrences with the same function.

Defaults make every existing row a once-only task, which is what all of them
are: `freq` NULL, and the rest carrying the values a non-repeating row would
have had anyway. Nothing already stored changes behaviour.

The three check constraints mirror the reminder ones. A `freq` the occurrence
walker cannot read means a task that silently stops firing, and silence is
the one failure nobody reports — there is nothing to see.

Revision ID: e1b53a97d64c
Revises: d4a61e07c2f8
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "e1b53a97d64c"
down_revision = "d4a61e07c2f8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("obligations", sa.Column("freq", sa.String(length=16), nullable=True))
    op.add_column(
        "obligations",
        sa.Column("interval", sa.Integer(), server_default="1", nullable=False),
    )
    op.add_column(
        "obligations",
        sa.Column(
            "by_weekday",
            postgresql.ARRAY(sa.Integer()),
            server_default="{}",
            nullable=False,
        ),
    )
    op.add_column("obligations", sa.Column("by_monthday", sa.Integer(), nullable=True))
    op.add_column(
        "obligations",
        sa.Column("at_hour", sa.Integer(), server_default="9", nullable=False),
    )
    op.add_column(
        "obligations",
        sa.Column("at_minute", sa.Integer(), server_default="0", nullable=False),
    )

    op.create_check_constraint(
        "obligation_valid_freq",
        "obligations",
        "freq IS NULL OR freq IN ('daily', 'weekly', 'monthly')",
    )
    op.create_check_constraint("obligation_positive_interval", "obligations", "interval >= 1")
    op.create_check_constraint(
        "obligation_sane_clock",
        "obligations",
        "at_hour BETWEEN 0 AND 23 AND at_minute BETWEEN 0 AND 59",
    )


def downgrade() -> None:
    # Bare names, not the `ck_obligations_` prefixed ones the naming
    # convention produces. `drop_constraint` applies the convention itself,
    # so handing it the full name asks for `ck_obligations_ck_obligations_…`
    # and fails. Learned the hard way on the `source_kind` constraint.
    op.drop_constraint("obligation_sane_clock", "obligations", type_="check")
    op.drop_constraint("obligation_positive_interval", "obligations", type_="check")
    op.drop_constraint("obligation_valid_freq", "obligations", type_="check")
    for column in ("at_minute", "at_hour", "by_monthday", "by_weekday", "interval", "freq"):
        op.drop_column("obligations", column)

"""The person waiting hears about the deadline

`Policy.assigner_lead` — "the assigner hears once, two hours out" — has been
in the engine since it was written and was never read by anything. Nothing
else told them either. So a promise made to one person, with a time on it,
produced three reminders on the promiser's phone and silence on theirs: not
before the deadline, and not when it passed.

That is the half of a tracked promise that makes it worth tracking. The person
who is owed something cannot act on it and cannot plan around it unless they
know it is about to be late — and "I'll send the deck by Friday 5 PM" is
exactly the thing people forget they were waiting for.

## The column

`obligations.waiting_lead_at`, which records that the one pre-deadline touch
has been sent.

A column rather than a counter, because `reminder_count` belongs to the
owner's reminders and is reset by every state change — a heads-up keyed off
it would be re-sent each time the row moved. And one touch rather than the
owner's three: more than that makes Tok-Tok a nag about somebody else's work,
which is the one thing more irritating than being nagged about your own.

The alert when a deadline passes needs no column. `deadline_passed` is a state
transition and the machine only allows it once.

## Nothing to backfill

Null means "not told yet", which is true of every existing row. A promise
whose deadline is already inside the two-hour window gets the heads-up on the
next sweep, which is late but correct — and a promise whose deadline has
passed is in `overdue` and does not qualify, so nobody is told about something
from last month.

Revision ID: d4b2e9f07c13
Revises: c3a8e71d05b2
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d4b2e9f07c13"
down_revision = "c3a8e71d05b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "obligations",
        sa.Column("waiting_lead_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    """The column goes and the heads-up stops being sent.

    Dropping this does not restore a previous behaviour, because there was
    none: nothing was ever sent to the person waiting before a deadline. The
    sweep reads the column, so a downgrade has to be paired with the code
    that reads it — which is the ordinary rule here and is stated because this
    one adds a notification rather than storing a setting.
    """
    op.drop_column("obligations", "waiting_lead_at")

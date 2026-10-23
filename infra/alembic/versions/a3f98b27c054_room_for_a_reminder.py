"""Room for a reminder

Item 7, stage 4a. `/v1/reminders` is about to become a facade over
`obligations`, and the condition on the whole exercise is that no client
breaks. That means every field `ReminderOut` carries has to have somewhere
truthful to come from, and four of them did not.

`reminder_type` is the eight-word taxonomy the app's own category filters
read — Follow-ups is `type === 'follow_up'`, Promises is
`type === 'promise'`. Nothing server-side branches on it, which is exactly
why it would have been easy to drop, and dropping it empties two screens
with no error anywhere. Distinct from `kind`, which is how the thing arrived
and which the engine does branch on.

`source` is typed-or-spoken, which is a different question from
`source_kind`: a message is a source, speech is a manner. `language` is the
tag for what was spoken — a label, never a sample; the task is English by
the time it reaches this table. `fire_count` is how many times the thing has
actually spoken over its whole life, which is neither `nag_count` (per
chasing episode) nor `reminder_count` (per phase), both of which are reset
on purpose.

All three strings are null for every existing row, which is the truth about
them: a reminder type on a task extracted from a meeting would be an
invention, not a default.

Not added: `source_transcript`. For a reminder somebody spoke, the words it
came from *are* the evidence for it, and `evidence` already means precisely
that. Two columns holding the same sentence for two different reasons is two
places to look and one of them eventually wrong.

`source_kind` gains `reminder`: a person asking to be reminded of something
themselves, with no assigner, nobody waiting and no model involved. It
belongs with the other four because it answers the same question — where did
this row come from — and it is what the facade selects on, so that surface
goes on showing exactly what it showed before rather than every obligation
in the table.

Revision ID: a3f98b27c054
Revises: f0a71c6b4e23
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a3f98b27c054"
down_revision = "f0a71c6b4e23"
branch_labels = None
depends_on = None

#: The constraint as it stands, so the downgrade can put it back exactly.
WITHOUT_REMINDER = "source_kind IN ('message', 'recording', 'document', 'ledger')"
WITH_REMINDER = "source_kind IN ('message', 'recording', 'document', 'ledger', 'reminder')"


def upgrade() -> None:
    op.add_column("obligations", sa.Column("reminder_type", sa.String(length=16), nullable=True))
    op.add_column("obligations", sa.Column("source", sa.String(length=16), nullable=True))
    op.add_column("obligations", sa.Column("language", sa.String(length=16), nullable=True))
    op.add_column(
        "obligations",
        sa.Column("fire_count", sa.Integer(), server_default="0", nullable=False),
    )

    # Bare name, not the `ck_obligations_` prefixed one: the naming
    # convention is applied by alembic itself, so handing it the full name
    # asks for the prefix twice.
    op.drop_constraint("obligation_valid_source", "obligations", type_="check")
    op.create_check_constraint("obligation_valid_source", "obligations", WITH_REMINDER)

    op.create_check_constraint(
        "obligation_valid_reminder_type",
        "obligations",
        "reminder_type IS NULL OR reminder_type IN ('personal', 'reply_required', "
        "'follow_up', 'promise', 'deadline', 'meeting', 'task', 'recurring')",
    )
    op.create_check_constraint(
        "obligation_valid_manner",
        "obligations",
        "source IS NULL OR source IN ('text', 'voice')",
    )


def downgrade() -> None:
    op.drop_constraint("obligation_valid_manner", "obligations", type_="check")
    op.drop_constraint("obligation_valid_reminder_type", "obligations", type_="check")
    op.drop_constraint("obligation_valid_source", "obligations", type_="check")
    # Anything created through the facade would fail the narrower constraint,
    # so it goes first. A downgrade that left those rows would put the table
    # in a state the constraint forbids and the next migration would fail on
    # data rather than on schema, which is the worse of the two errors to
    # debug.
    op.execute("DELETE FROM obligations WHERE source_kind = 'reminder'")
    op.create_check_constraint("obligation_valid_source", "obligations", WITHOUT_REMINDER)

    for column in ("fire_count", "language", "source", "reminder_type"):
        op.drop_column("obligations", column)

"""Added without being asked, and when

Two things the product could not tell apart: a task a person made, and a task
that appeared because a model was confident. They are the same row today, and
the difference is the whole of whether "undo" is an honest word for reversing
it — a task somebody typed is theirs to *cancel*; a task that arrived on its
own is theirs to *undo*, and the two are different claims about whose
decision is being reversed.

A timestamp rather than a boolean, for two reasons. It records when the
assistant acted, which is the one piece of evidence anybody would want when
asking why a task they do not recognise is on their list. And it reads as a
fact rather than a flag: null means nobody did this automatically, which is
the truthful value for every row that already exists — including the ones the
chat engine has been creating live all along, since marking those
retroactively would offer to "undo" tasks people have been relying on for
weeks.

No index. It is read with the row it belongs to and never queried across.

Revision ID: f1c84b29d70e
Revises: e6b1a74f2c09
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f1c84b29d70e"
down_revision = "e6b1a74f2c09"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "obligations",
        sa.Column("auto_created_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("obligations", "auto_created_at")

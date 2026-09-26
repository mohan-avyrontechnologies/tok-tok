"""reminders: what kind of reminder this is

`status` says where a reminder is in its life and `source` says how it was
created. Neither says what it *is* — whether somebody is waiting on a reply,
whether it is a promise one person made to another, or whether it is simply a
note to self. Every type fires identically today and nothing branches on this
column; it exists now so that rows written from here on carry the answer,
rather than a later migration having to infer it from a title.

Two adjustments to what autogenerate produced, both of which would have been
outages:

- It emitted `nullable=False` with no default. `reminders` is not empty, so
  that statement fails outright — there is no value for the existing rows.
  Added with a server default so the backfill is the same statement, then the
  default is dropped: the model declares only a Python-side default, and a
  column whose server default outlives the migration shows up as a permanent
  diff in every future autogenerate run.

- It did not notice the CheckConstraint. Autogenerate rarely does. Without it
  the eight values are enforced by Pydantic on the way in and by nothing at
  all in the database, which is exactly the kind of gap that stays invisible
  until something writes directly to the table.

Revision ID: cdaadd9c1e08
Revises: fe4637f9a25c
Create Date: 2026-09-27 00:07:32.030141
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "cdaadd9c1e08"
down_revision: str | None = "fe4637f9a25c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

VALID_TYPES = (
    "personal",
    "reply_required",
    "follow_up",
    "promise",
    "deadline",
    "meeting",
    "task",
    "recurring",
)


def upgrade() -> None:
    op.add_column(
        "reminders",
        sa.Column("type", sa.String(length=16), nullable=False, server_default="personal"),
    )
    # Every existing reminder is somebody reminding themselves of something,
    # which is what `personal` means — so the backfill above is not a
    # placeholder, it is the right answer for all of them.
    op.alter_column("reminders", "type", server_default=None)
    op.create_check_constraint(
        "valid_type",
        "reminders",
        "type IN ({})".format(", ".join(f"'{value}'" for value in VALID_TYPES)),
    )


def downgrade() -> None:
    op.drop_constraint("valid_type", "reminders", type_="check")
    op.drop_column("reminders", "type")

"""preferences: quiet hours, and what to be told about

Revision ID: 6d56499c5761
Revises: dbf2318bd0b2
Create Date: 2026-10-08 02:12:41.183454

Six columns on `users` rather than a preferences table. One row per person
either way, every read of them happens beside a read of the user, and a second
table would be a join on every notification decision for no benefit.

Every default reproduces what was hardcoded before it, so applying this changes
nothing for anybody until they say otherwise:

  quiet_hours_enabled  true   `core.obligations.Policy` has always had a window
  quiet_start_hour     21     and these have always been its hours
  quiet_end_hour       8
  notify_push          true   push already went to every registered device
  notify_obligations   true   nothing nags yet; when it does, this is the
                              opt-out, and it defaults to the current answer
  default_recording_language  NULL, meaning "follow preferred_language", which
                              is what the recording flow already does

`server_default` on all five booleans and integers, not just `default`: these
arrive on a populated table and Postgres needs its own answer for the rows that
predate them. Without it the backfill is a NOT NULL violation on the first
existing user, and `alembic check` stays dirty afterwards. That lesson is
already written on the `timezone` column.

The two check constraints are added by hand. Alembic's autogenerate compares
tables, columns, indexes and types — it does not compare check constraints, so
it reported the six columns and silently omitted both. The constraints matter
more than usual here because the sweep reads these hours to decide whether to
stay quiet: an hour of 25 would make `is_quiet` wrong for one person, forever,
with nothing anywhere to report it.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6d56499c5761"
down_revision: str | None = "dbf2318bd0b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("quiet_hours_enabled", sa.Boolean(), server_default="true", nullable=False),
    )
    op.add_column(
        "users", sa.Column("quiet_start_hour", sa.Integer(), server_default="21", nullable=False)
    )
    op.add_column(
        "users", sa.Column("quiet_end_hour", sa.Integer(), server_default="8", nullable=False)
    )
    op.add_column(
        "users", sa.Column("notify_push", sa.Boolean(), server_default="true", nullable=False)
    )
    op.add_column(
        "users",
        sa.Column("notify_obligations", sa.Boolean(), server_default="true", nullable=False),
    )
    op.add_column(
        "users", sa.Column("default_recording_language", sa.String(length=16), nullable=True)
    )

    # Added after the columns, so they are checked against data that already
    # satisfies them rather than against an empty column that does not exist.
    op.create_check_constraint(
        "quiet_start_hour_is_an_hour",
        "users",
        "quiet_start_hour >= 0 AND quiet_start_hour <= 23",
    )
    op.create_check_constraint(
        "quiet_end_hour_is_an_hour",
        "users",
        "quiet_end_hour >= 0 AND quiet_end_hour <= 23",
    )


def downgrade() -> None:
    # Constraints first: dropping a column that one still references is an
    # error on some versions and a silent orphan on others.
    op.drop_constraint("quiet_end_hour_is_an_hour", "users", type_="check")
    op.drop_constraint("quiet_start_hour_is_an_hour", "users", type_="check")

    op.drop_column("users", "default_recording_language")
    op.drop_column("users", "notify_obligations")
    op.drop_column("users", "notify_push")
    op.drop_column("users", "quiet_end_hour")
    op.drop_column("users", "quiet_start_hour")
    op.drop_column("users", "quiet_hours_enabled")

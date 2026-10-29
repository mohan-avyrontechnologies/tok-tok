"""Reconcile the models and the schema

`alembic check` had about twenty complaints, and it had been unable to run in
CI for four days behind a broken MinIO pull — so this is drift that
accumulated unseen rather than anything introduced recently. None of it came
from the obligation work: no `reply_wait`, `answered_at` or `waiting_lead_at`
appears in it.

Three kinds of complaint, and only two of them belong in a migration.

## Server defaults — fixed in the models, not here

Eight columns have a server default in the database that the models did not
declare: `geocode_results.candidates`, `ledger_entries.state`,
`source_kind` and `confidence`, `notification_deliveries.addressed` and
`announced`, and `recordings.speakers` and `money`.

Autogenerate proposed dropping all eight from the database, which is the
wrong direction. They are there because the migration that added each column
NOT NULL needed a default to fill existing rows, and they are still load
bearing for anything that inserts without naming the column — a raw SQL
insert in a migration or a fixture. The models now declare `server_default`
alongside the Python-side `default`, so the metadata matches the database and
the database is left alone.

## The two live-row partial indexes — also fixed in the models

`ix_obligations_live_due` and `ix_reminders_live_due` were created in
`b93f7a2c15d8` and never added to the metadata, so autogenerate kept
proposing to drop them. They are the indexes the two unbounded sweeps in the
product depend on. Declared in `models.py` now, with their
`postgresql_where` predicates — which autogenerate cannot compare, so the
predicate is not something `alembic check` will police, but the name and the
columns are, and that is what stops it asking to drop them.

## What is actually left for a migration

**Eight columns that should never have been nullable.** `TimestampMixin`
declares `created_at` and `updated_at` NOT NULL and the migration that
created these five tables made them nullable. Checked on a branch of
production before writing this: every one of the eight has **zero** NULLs,
across tables of 0, 2, 22 and 24 rows, and all eight carry
`server_default now()`. So `SET NOT NULL` cannot fail on existing data.

**Two indexes with the wrong name.** `f3a9d1c04e77` hand-named
`ix_location_points_share` and `ix_location_history_grants_viewer`, while the
models declare the columns `index=True` and SQLAlchemy therefore expects
`ix_location_points_share_id` and `ix_location_history_grants_viewer_id`.

Renamed with `ALTER INDEX`, not dropped and recreated. A rename is a
catalogue update — instant, and it takes no lock worth the name. Autogenerate
proposed a drop and a create, which on a bigger table would be a rebuild and
a window with no index at all; the tables are tiny today and that is not a
reason to write the worse statement.

Revision ID: e7c1a4b92d60
Revises: d4b2e9f07c13
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e7c1a4b92d60"
down_revision = "d4b2e9f07c13"
branch_labels = None
depends_on = None

#: The eight, as (table, column). All have `server_default now()`.
TIMESTAMPS = (
    ("location_history_grants", "created_at"),
    ("location_points", "created_at"),
    ("location_settings", "created_at"),
    ("location_settings", "updated_at"),
    ("location_shares", "created_at"),
    ("location_shares", "updated_at"),
    ("places", "created_at"),
    ("places", "updated_at"),
)

#: (table, current name, name the models expect).
RENAMES = (
    ("location_points", "ix_location_points_share", "ix_location_points_share_id"),
    (
        "location_history_grants",
        "ix_location_history_grants_viewer",
        "ix_location_history_grants_viewer_id",
    ),
)


def upgrade() -> None:
    for table, column in TIMESTAMPS:
        op.alter_column(
            table,
            column,
            existing_type=sa.DateTime(timezone=True),
            existing_server_default=sa.text("now()"),
            nullable=False,
        )

    for _table, old, new in RENAMES:
        op.execute(f"ALTER INDEX {old} RENAME TO {new}")


def downgrade() -> None:
    """Back to nullable and the old index names.

    Worth saying what this does not restore: the eight server defaults and the
    two partial indexes are untouched by `upgrade`, because they were
    reconciled in the models rather than in the database. There is nothing
    here to undo for them, and a downgrade of this revision paired with the
    old `models.py` would simply report the same drift again.
    """
    for _table, old, new in RENAMES:
        op.execute(f"ALTER INDEX {new} RENAME TO {old}")

    for table, column in TIMESTAMPS:
        op.alter_column(
            table,
            column,
            existing_type=sa.DateTime(timezone=True),
            existing_server_default=sa.text("now()"),
            nullable=True,
        )

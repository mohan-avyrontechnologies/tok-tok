"""documents: key points, details and how much was read

The summary used to be one string built from the opening four chunks, which
answers "what is this document" and cannot answer "what is the account
number" — that number is as likely to be on page three as page one.

So a document now carries three more things: the points that would matter a
week later, the specific values it states, and whether the whole of it was
read.

That last column is the one worth explaining. Extraction reads up to a
budget, and beyond it stops. Without somewhere to record that, an empty
`details` would mean "this document states none of these" while sometimes
meaning "we stopped before we got there" — the kind of quiet wrongness
somebody acts on.

`server_default` on all three, which alembic does not generate and which this
would fail without: these are NOT NULL columns going onto a table that
already has rows, and Postgres has to be told what those rows get.

Then dropped again, in the same migration. The default exists to fill rows
that predate the column and for no other reason — left in place it becomes a
second source of truth for what a new document starts with, disagreeing
silently with the model the day one of them changes. `alembic check` catches
exactly that, which is how this was noticed.

Revision ID: e224f14d98a3
Revises: e5a42690a5f1
Create Date: 2026-09-30 16:11:44.685250
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e224f14d98a3"
down_revision: str | None = "e5a42690a5f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column(
            "key_points",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "documents",
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "documents",
        sa.Column(
            "details_partial",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )

    # Existing rows now have a value; the application supplies it from here on.
    for column in ("key_points", "details", "details_partial"):
        op.alter_column("documents", column, server_default=None)


def downgrade() -> None:
    op.drop_column("documents", "details_partial")
    op.drop_column("documents", "details")
    op.drop_column("documents", "key_points")

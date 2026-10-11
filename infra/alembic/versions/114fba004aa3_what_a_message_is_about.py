"""what a message is about

Revision ID: 114fba004aa3
Revises: 607b734baef3
Create Date: 2026-10-10 08:30:00.000000

Three columns for one feature: spoken announcements of work messages.

`messages.category` is what the classifier decided, from the closed set in
`core.announcements`. Nullable, and it stays null for everything the
classifier never looks at — system notices, empty bodies, attachments with
no caption. So it is three-valued in practice: a category, "not yet
classified", and "nothing here to classify". All three render as no label,
which is correct for each, and none of them needs a separate flag to say
which it is.

It is also the cache. The job checks this column before calling a model, so
a retried delivery does not pay twice and a message classified once keeps
its answer. Deliberately not indexed: nothing queries messages *by*
category, it is only ever read alongside the row it belongs to.

`users.announce_enabled` defaults true, and that is the uncomfortable half.
The announcement replaces the notification title rather than adding a
notification, so with it off nothing is lost but a personalised line — and
with it on a phone can speak. Off by default is a feature nobody discovers.
The sound is gated again on the device, by the notification channel, which
is where Do Not Disturb and the system volume already have their say.

`users.announce_categories` is nullable *and* the nullability is load-
bearing. NULL means "has not chosen", which is read as all of the
announcing categories. `[]` means somebody opened the screen and turned
every one of them off, and must hear nothing. Collapsing the two — a
`server_default` of `'[]'`, say — would silence every existing user the
moment this deployed, which is the kind of migration that looks successful.

`server_default` on the boolean only, because it arrives NOT NULL on a
populated table and Postgres needs its own answer for the fourteen rows
that predate it. The JSONB column is nullable and needs none.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "114fba004aa3"
down_revision: str | None = "607b734baef3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("category", sa.String(length=16), nullable=True))
    op.add_column(
        "users",
        sa.Column(
            "announce_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "announce_categories",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "announce_categories")
    op.drop_column("users", "announce_enabled")
    op.drop_column("messages", "category")

"""keeping message text off a lock screen

Revision ID: c93a7f1e5b02
Revises: a71f3c92d04e
Create Date: 2026-10-14 10:20:00.000000

One column on `devices`, for the app lock's notification option.

It sits on the device rather than on the user, and that is the whole
argument. Somebody with a locked phone at work and an unlocked tablet at
home wants message text hidden on one and not the other; a user-level
setting would quietly impose one choice on both. "Local to this device" is
what the feature means, and `devices` is the only table that says it.

Why the server needs to know at all, given the lock itself is entirely
local: on Android a notification's lock-screen visibility belongs to its
*channel*, and a channel's settings freeze the moment it is created. An app
cannot turn visibility down on a channel it already made — the only way to
ship different settings is a different channel id — and the channel is
named by the push payload, which the server builds. So the phone says what
it wants once, at registration, and the server addresses its pushes
accordingly.

`server_default='false'` because the column arrives NOT NULL on a populated
table and Postgres needs an answer for the rows that predate it. False is
also the right default on its own terms: this is only reachable with the app
lock on, which is itself off by default, and a notification that silently
stopped showing its content would look like a delivery failure.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c93a7f1e5b02"
down_revision: str | None = "a71f3c92d04e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "devices",
        sa.Column(
            "hide_notification_content",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("devices", "hide_notification_content")

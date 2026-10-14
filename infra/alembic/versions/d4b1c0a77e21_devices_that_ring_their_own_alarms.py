"""devices that ring their own alarms

Revision ID: d4b1c0a77e21
Revises: c93a7f1e5b02
Create Date: 2026-10-14 16:40:00.000000

One column on `devices`, for the same reason as `hide_notification_content`
next door: the setting is a property of a phone, and the thing it changes is
which *channel* the server addresses its pushes to.

## What it is for

A phone with the native alarm ringer schedules its own exact alarms and rings
them from a foreground service, looping until somebody presses Done. The
server still sweeps due reminders and still pushes them, because the push is
the backstop for a reminder the phone never synced — created on another
device, or while this one was offline.

On a phone that rings natively those two overlap, and the overlap is not
harmless. The pushed notification lands on `reminders-v3`, whose sound is a
sixty-second file the *system* plays, once, with no handle the app can use to
stop it. So Done silences the service's looping alarm and the pushed sound
keeps going to its end. The reported symptom was the opposite of the feature:
"it still stops after a fixed time instead of ringing until I act".

An app cannot fix this from its side. A channel's sound freezes when the
channel is created, so `reminders-v3` can never be quietened on a phone that
already has it, and the channel is named by the push payload, which the
server builds. So the phone says once, at registration, whether it rings its
own alarms, and the sweep addresses a silent channel to the ones that do.

## Why false is the right default

`server_default='false'` is needed at all because the column arrives NOT NULL
on a populated table. It is also correct on its own terms, and the direction
of the error matters: a device wrongly marked `true` gets a silent push and no
alarm at all, while one wrongly marked `false` gets the old sixty seconds. One
of those is a missed reminder and the other is a reminder that rings the way
it used to.

Every row that predates this column belongs to a build with no native ringer,
so false is also simply true of them.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4b1c0a77e21"
down_revision: str | None = "c93a7f1e5b02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "devices",
        sa.Column(
            "rings_natively",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("devices", "rings_natively")

"""devices that can read an announcement aloud

Revision ID: e7c2f9a4b118
Revises: d4b1c0a77e21
Create Date: 2026-10-14 18:10:00.000000

The third column on `devices` with the same shape and the same reason, and at
this point the pattern is the point: the sound a notification makes belongs to
its *channel*, a channel's settings freeze when it is created, and the channel
is named by the push payload the server builds. So any question of the form
"what should this phone hear" has to be answered by the phone once, at
registration, and remembered here.

## What it is for

A phone with the native speaker can read the whole announcement — "Hey Uday,
you got a meeting message" — using Android's own TextToSpeech, from a
foreground service started by a push. The bundled clips it replaces can never
say a name, because they are recorded before any message exists.

Both cannot sound. The announcement push lands on a channel whose sound *is*
the clip, played by the system, and a phone that also speaks would say the
same thing twice over itself. So the sweep addresses a silent channel to the
phones that speak, and the service owns the sound — reading the line, or
playing the clip itself if the engine turns out to be missing or has no voice
for the language.

## Why false is the right default, again

`server_default='false'` is needed because the column arrives NOT NULL on a
populated table, and it is also the safe direction. A device wrongly marked
`true` gets a silent channel and says nothing; one wrongly marked `false`
gets the clip, which is the behaviour every build before this had. One of
those is a missing announcement and the other is the old feature.

The client only reports `true` when the engine answered that it has a voice
for at least one of the three languages — not merely when the module is
present.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e7c2f9a4b118"
down_revision: str | None = "d4b1c0a77e21"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "devices",
        sa.Column(
            "speaks_natively",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("devices", "speaks_natively")

"""Held until the person says otherwise

Item 7, stage 3. The second of the two things a reminder can do and an
obligation could not: be paused. A repeating reminder has a `paused` status,
somebody holds the 7 AM one while they are travelling, and it stops firing
without being lost.

A column rather than a state, and that is the decision worth recording. The
obligation `state` says where the work has got to — agreed, promised, due
soon, being chased — and a `paused` state would have to replace whichever of
those was true, leaving nothing to resume *to*. Something that was
`promised` has to come back `promised`, not come back `accepted` and lose
the fact that the owner put a time on it themselves. So the hold is kept
beside the state instead of in it.

`awaiting_exit` and `snoozed_until` are the same shape for the same reason:
a thing that suppresses firing is not a thing that happened to the
commitment. And it stays distinct from `snoozed_until` — a snooze is "not
now" and expires by itself; this is "not until I say" and does not.

Everything that could make a task speak now checks it: the time sweep, the
fence list, and the crossing handler. The last matters most and is the one
that would have been missed, because the phone can still be holding a fence
registered before the hold was put on — so a paused task whose place
somebody walks past would have gone off with nothing on screen explaining
why.

Null for every existing row, which is the truth about all of them: nobody
has paused anything, because until now nobody could.

Revision ID: f0a71c6b4e23
Revises: e1b53a97d64c
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f0a71c6b4e23"
down_revision = "e1b53a97d64c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "obligations",
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("obligations", "paused_at")

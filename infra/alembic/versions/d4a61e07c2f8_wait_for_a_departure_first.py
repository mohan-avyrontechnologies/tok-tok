"""Wait for a departure first

A reminder set to fire when you are near home, set while you are at home,
fired immediately. Android answers "am I inside this?" the moment a fence is
registered — by delivering an enter event for every circle the phone is
standing in — and setting a new place reminder changes the fence set, which
re-registers, which produces exactly that. The answer was correct and it was
not an arrival: nobody had gone anywhere.

`place-fences.ts` already suppressed the *re-registration* case inside one
process, and could not cover the two that matter: a fence set that genuinely
changed, and a fresh process after a reboot or force-stop. Both hand Android
a new list and both produce an immediate enter, so the guard has to live
somewhere that outlives the process.

So the phone now says which kind of enter it is, and this column holds what
the server does with that: a task whose place the phone is *already inside*
waits for a departure before the next arrival counts. One flag per task
rather than one per person-and-place, because `crossed` already walks the
tasks at a place and can set or clear all of them in the same pass — and a
`user_at_place` table would be a second thing to keep in step with the only
two events that ever change it.

Defaults to false, which is the behaviour every existing row has had: an
arrival fires. A row only starts waiting once a phone reports standing
inside its place, so nothing already set up changes its mind about firing.

Revision ID: d4a61e07c2f8
Revises: c2f71d84a0b6
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d4a61e07c2f8"
down_revision = "c2f71d84a0b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "obligations",
        sa.Column(
            "awaiting_exit", sa.Boolean, nullable=False, server_default=sa.text("false")
        ),
    )


def downgrade() -> None:
    op.drop_column("obligations", "awaiting_exit")

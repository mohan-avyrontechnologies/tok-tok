"""An unanswered ask tells both people

A question asked in a chat was nudged on the owner at twenty minutes, then
every thirty, four times, and then escalated once to the asker and went
quiet. Both ends of that were wrong.

Twenty minutes chases somebody about a message they may not have finished
reading. And the asker — the person actually waiting — heard nothing until
the fourth nudge had been ignored, so the common outcome was them assuming it
had been handled.

It is now the asker's own wait, four hours by default, and then every fifteen
minutes until the question is answered or they call it off. Both people hear
about it each time, in opposite sentences: the person asked is told somebody
is waiting for their reply, and the asker is told there has been no reply.

## The column

`users.reply_wait`, one of the four values `open_task_reminders` already
uses — same vocabulary, different default. Four hours rather than one, and
the difference is who is being chased: an open task is a note to yourself and
an hour of quiet is politeness, while an unanswered question is somebody
*else* being nudged.

It is the **asker's** setting. Read off the person being chased it would be
the opposite of a setting: they could switch off their own chasing, and the
asker would have no way to know their question had gone nowhere.

## Nothing to backfill

The column has a server default and the cadence is computed from it, so
existing `waiting_for_response` rows pick up the new timing on the next
sweep. They were on the old schedule, which means a row mid-way through its
four nudges will now be nudged every fifteen minutes instead of stopping —
which is the intended change, applied to the rows that most need it.

Revision ID: c3a8e71d05b2
Revises: b7f1c268ae34
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c3a8e71d05b2"
down_revision = "b7f1c268ae34"
branch_labels = None
depends_on = None

#: Bare, because `create_check_constraint` applies the `ck_users_` prefix
#: from the metadata naming convention and `drop_constraint` applies it too.
NAME = "reply_wait_known"


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("reply_wait", sa.String(length=16), nullable=False, server_default="after_4h"),
    )
    # One of the two exits from the chase: the person asked said something.
    #
    # A column rather than a state, which is the same choice `snoozed_until`
    # and `paused_at` made. `state` says where the *work* has got to, and a
    # reply is not a verdict on the work — reading it as `accepted` would
    # record an agreement nobody made, turning "no, I can't" into a promise.
    op.add_column(
        "obligations",
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        NAME,
        "users",
        "reply_wait IN ('immediately', 'after_1h', 'after_4h', 'when_i_ask')",
    )


def downgrade() -> None:
    """The column goes and the old cadence does not come back.

    Dropping this returns the setting to not existing, so `Policy`'s own
    default applies — which is the new four-hours-then-fifteen-minutes
    timing, not the old twenty-and-thirty. That is deliberate: the cadence
    lives in code and this migration only ever stored the per-person
    override.
    """
    op.drop_column("obligations", "answered_at")
    op.drop_constraint(NAME, "users", type_="check")
    op.drop_column("users", "reply_wait")

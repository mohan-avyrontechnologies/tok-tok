"""Which voice is which person

A transcript labels voices `Speaker 1` and `Speaker 2`, which is as much as
diarisation can honestly claim: it can tell two voices apart, and it cannot
know whose they are. Everything downstream then had to guess. The extraction
was told the reader's display name and asked whether each action item was
theirs, and when it said nothing useful the owner inherited the task by
default — so a meeting where somebody else promised something produced a
suggestion for the person holding the phone, and the transcript above it read
`Speaker 2` with no way to say "that one is me" or "that one is Hari".

This column is the person's own answer, which is the only reliable source
there is. A map from the label the transcript used to who was speaking:

    {"Speaker 1": {"user_id": "usr_abc", "name": "Dinesh"},
     "Speaker 2": {"user_id": null, "name": "the landlord"}}

Both halves are kept on purpose. `user_id` is what attribution needs — it is
how an action item becomes somebody's obligation rather than a name in a
sentence. `name` is what the transcript needs, and it is kept even when a
`user_id` is present so the page still reads correctly if that account is
later deleted, and so somebody who is not in the app at all can still be
named on their own words.

JSONB rather than a `recording_speakers` table. There is at most a handful of
voices in a recording, they are only ever read with the recording itself, and
they are only ever written as a complete set — a row per speaker would buy
referential integrity over a `user_id` that is deliberately allowed to be
absent, and pay for it with a join on every read.

Empty for every recording made before this, which is the truthful value:
nobody has said who was speaking.

Revision ID: e6b1a74f2c09
Revises: d58a2b7c91e3
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "e6b1a74f2c09"
down_revision = "d58a2b7c91e3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "recordings",
        sa.Column(
            "speakers",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("recordings", "speakers")

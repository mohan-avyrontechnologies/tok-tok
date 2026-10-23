"""A place somebody only mentioned

"Meet Hari at Manikonda" could not become a reminder, because nothing in the
product could turn a name into a coordinate and a fence needs one. This is the
storage half of fixing that, and it is shaped by one decision that is worth
writing down because the obvious alternative looks better.

## `mentioned` is a kind of place, not a second table

A fence watches a `Place`. An obligation's `place_id` points at a `Place`. The
sweep joins `Place`. A parallel `mentioned_places` table would have meant
teaching all three about a second kind of place in order to express something
that is one column — and the fence list is the load-bearing part of the
feature that already works, so the change that touches it least is the right
one.

What makes a mentioned place different is only that the Places screen does not
list it. Manikonda should not sit beside home and office: those two are places
somebody deliberately set up, and a locality that came out of one sentence is
a detail of the task that named it. A Places screen that filled with every
word anybody said would stop being a list of *your* places.

## `mention_count` and `said_as`

`said_as` is the normalised form of the words — "manikonda" — and it is what
makes the confirmation a one-time thing. The next task naming the same place
finds this row and asks nothing. Per person, because two people saying
"Manikonda" may well mean different ones, and a shared answer would be a
stranger's choice imposed silently.

`mention_count` is how a mentioned place becomes a real one: at two, it is
promoted to `custom` and appears in the Places screen. Twice is evidence that
this is somewhere the person actually goes; once is a coincidence.

## The cache is a separate table because it is shared

`geocode_results` is keyed on the query and *not* on a user. A locality
resolves to the same coordinates for everybody who ever says it, so the second
person to mention Manikonda costs a database read rather than a request to a
volunteer-run service. That is what makes using Nominatim at all defensible —
see `providers/nominatim.py` for the policy this is written against.

Revision ID: c2f71d84a0b6
Revises: b8e46c1f3a95
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from sqlalchemy.sql import func

revision = "c2f71d84a0b6"
down_revision = "b8e46c1f3a95"
branch_labels = None
depends_on = None

ID_LENGTH = 26


def upgrade() -> None:
    op.add_column(
        "places",
        sa.Column("mention_count", sa.Integer, nullable=False, server_default="0"),
    )
    # The normalised words, so the same name said twice finds the same place.
    op.add_column("places", sa.Column("said_as", sa.String(120)))
    op.create_index(
        "ix_places_said_as",
        "places",
        ["user_id", "said_as"],
        postgresql_where=sa.text("said_as IS NOT NULL"),
    )
    op.drop_constraint("valid_place_kind", "places", type_="check")
    op.create_check_constraint(
        "valid_place_kind",
        "places",
        "kind IN ('home', 'office', 'custom', 'mentioned')",
    )

    op.create_table(
        "geocode_results",
        sa.Column("id", sa.String(ID_LENGTH), primary_key=True),
        # The normalised query plus the bias, because "Manikonda" searched
        # near Hyderabad and near Delhi are different questions with
        # different best answers.
        sa.Column("query_key", sa.String(200), nullable=False, unique=True),
        # The candidates as the geocoder gave them, in order.
        sa.Column(
            "candidates",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        # Which driver answered. A cached result from the stub must never be
        # served to a production request that expects the real thing.
        sa.Column("driver", sa.String(32), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=func.now(), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_table("geocode_results")
    op.drop_constraint("valid_place_kind", "places", type_="check")
    op.create_check_constraint(
        "valid_place_kind",
        "places",
        "kind IN ('home', 'office', 'custom')",
    )
    op.drop_index("ix_places_said_as", table_name="places")
    op.drop_column("places", "said_as")
    op.drop_column("places", "mention_count")

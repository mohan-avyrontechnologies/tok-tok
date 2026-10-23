"""Money heard in a recording, and chased like anything else

The extraction now reports debts alongside the action items, and the reading
that turns them into ledger entries runs as a separate job — the transcript
has to be committed before anything reads it, which is what makes a long
meeting survive a worker restart. So the debts have to be written down
somewhere between the two, and this is that place.

Shaped like `action_items`: a list of objects, validated on the way out
rather than on the way in, so a model that invents a field cannot fail the
transcription that already succeeded. `core/money.py` is what decides which
of them are real.

Its own revision rather than part of `a7d35e81b602`, which creates the ledger
tables. They land together and could have been one file, but the ledger stands
on its own — somebody can keep a ledger by hand with nothing extracting
anything — and a migration that mixes "a new feature" with "a column for one
of its inputs" is harder to read back later than two that each say one thing.

Revision ID: b8e46c1f3a95
Revises: a7d35e81b602
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "b8e46c1f3a95"
down_revision = "a7d35e81b602"
branch_labels = None
depends_on = None


#: The sources an obligation may come from, with `ledger` added.
#:
#: A debt with a date on it is chased through the obligation table rather than
#: through a second reminder path written for money — "Collect ₹2,000 from
#: Hari by Friday" is a thing to chase, and that table is what knows how to
#: nag about one. So `source_kind` gains a fourth value.
#:
#: Worth noting what this constraint did right: it is a closed vocabulary in
#: the database, so the new value failed loudly on the first insert instead of
#: being written and read back wrongly later. This project has been bitten
#: three times by closed sets that failed *after* the work had committed; this
#: one failed before.
SOURCES = ("message", "recording", "document", "ledger")


def upgrade() -> None:
    op.add_column(
        "recordings",
        sa.Column(
            "money",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    # The bare name, not the prefixed one. Alembic's naming convention turns
    # `obligation_valid_source` into `ck_obligations_obligation_valid_source`
    # on the way to the database — and applies that same convention to a name
    # passed to `drop_constraint`, so passing the prefixed form asks it to
    # drop `ck_obligations_ck_obligations_obligation_valid_source`, which does
    # not exist.
    op.drop_constraint("obligation_valid_source", "obligations", type_="check")
    op.create_check_constraint(
        "obligation_valid_source",
        "obligations",
        "source_kind IN " + str(SOURCES),
    )


def downgrade() -> None:
    op.drop_constraint("obligation_valid_source", "obligations", type_="check")
    op.create_check_constraint(
        "obligation_valid_source",
        "obligations",
        "source_kind IN ('message', 'recording', 'document')",
    )
    op.drop_column("recordings", "money")

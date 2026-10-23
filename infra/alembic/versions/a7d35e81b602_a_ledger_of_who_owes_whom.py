"""A ledger of who owes whom

The product has been able to hear "Hari should give me two thousand" since the
day it could transcribe, and had nowhere to put it. No amount, no currency, no
direction and no counterparty was captured anywhere — so the one kind of thing
people most reliably forget, and most reliably fall out over, was the one kind
of thing it could not keep.

## Two tables, because a part payment is a fact

`ledger_entries` is the debt. `ledger_payments` is each payment against it,
and settling in full is simply a payment for the whole outstanding amount —
one code path rather than a settle flow and a part-payment flow that have to
agree. The alternative, a running `paid` column, loses the answer to "when did
they give me the first five hundred", which is exactly the question a ledger
exists to answer.

## Integers, not numerics

`amount_minor` is a whole number of the currency's smallest unit: paise,
cents. Not `numeric`, which would be correct arithmetic in the database and
then be read into a Python float by somebody adding two rows together. The
conversion happens once, in `core/money.py`, and everything downstream deals
in integers.

`currency` is stored per row rather than per account. Somebody who is owed
₹2,000 by a cousin and $50 by a colleague has two debts and not one, and
nothing in this schema may add them together.

## One-sided on purpose

An entry lives in exactly one person's ledger. The counterparty is a `user_id`
when we can resolve one and a plain name when we cannot — "the landlord" is a
perfectly good counterparty — and in neither case does the entry appear on
their side or notify them. A shared ledger needs both people to agree about
every row, which is a different and much larger feature; this one is a private
note that happens to be written for you. It is also what makes the whole table
safe to fill in automatically: a wrong row embarrasses nobody but the person
who can delete it.

`state` carries `void` for a row the person said was never real — distinct
from `deleted`, which is tidying, and from `settled`, which is money that
moved. Keeping them apart is what lets "what did the assistant get wrong" stay
a countable number as the confidence bar moves.

Revision ID: a7d35e81b602
Revises: f1c84b29d70e
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.sql import func

revision = "a7d35e81b602"
down_revision = "f1c84b29d70e"
branch_labels = None
depends_on = None

ID_LENGTH = 26


def upgrade() -> None:
    op.create_table(
        "ledger_entries",
        sa.Column("id", sa.String(ID_LENGTH), primary_key=True),
        sa.Column(
            "owner_id",
            sa.String(ID_LENGTH),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # Null when the other party is not an account. The text is kept in
        # both cases: it is what was actually said, and it is what the row
        # still reads as if that account is ever deleted.
        sa.Column(
            "counterparty_id",
            sa.String(ID_LENGTH),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("counterparty_text", sa.String(120)),
        sa.Column("direction", sa.String(16), nullable=False),
        sa.Column("amount_minor", sa.BigInteger, nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default="open"),
        # What it was for, in the words that were used.
        sa.Column("note", sa.Text),
        sa.Column("due_at", sa.DateTime(timezone=True)),
        sa.Column("due_text", sa.String(200)),
        sa.Column("source_kind", sa.String(16), nullable=False, server_default="manual"),
        # Wider than an id, because it holds a *reference* and not always an
        # id. One recording can mention two debts, so the reference is
        # "this recording, the second debt in it" — and the first version of
        # this column was `String(26)`, which the second half of that does not
        # fit in. It failed loudly, which is the right way for a length to be
        # wrong.
        sa.Column("source_id", sa.String(64)),
        # The sentence this was read out of, which is the answer to "why does
        # my ledger think this".
        sa.Column("evidence", sa.Text),
        sa.Column("confidence", sa.Float, nullable=False, server_default="0"),
        sa.Column("auto_created_at", sa.DateTime(timezone=True)),
        sa.Column("settled_at", sa.DateTime(timezone=True)),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "direction IN ('owed_to_me', 'owed_by_me')", name="valid_ledger_direction"
        ),
        sa.CheckConstraint("state IN ('open', 'settled', 'void')", name="valid_ledger_state"),
        # Enforced here as well as in `core/money.py`, because this is the one
        # that still holds if a future caller skips the parser. A debt has a
        # direction rather than a sign, so a negative amount is not a debt
        # pointing the other way — it is a bug.
        sa.CheckConstraint("amount_minor > 0", name="positive_ledger_amount"),
    )
    # The list: one person's open debts, newest first.
    op.create_index("ix_ledger_owner_state", "ledger_entries", ["owner_id", "state", "created_at"])
    # The balances: grouped by who, which is how the tab is read.
    op.create_index("ix_ledger_owner_party", "ledger_entries", ["owner_id", "counterparty_id"])
    # Dedupe: one entry per source sentence. A retried worker job is an
    # ordinary event, and a ledger that doubles a debt because a queue
    # redelivered is a ledger that cannot be trusted at all.
    op.create_index(
        "ix_ledger_source",
        "ledger_entries",
        ["owner_id", "source_kind", "source_id"],
        postgresql_where=sa.text("source_id IS NOT NULL"),
    )

    op.create_table(
        "ledger_payments",
        sa.Column("id", sa.String(ID_LENGTH), primary_key=True),
        sa.Column(
            "entry_id",
            sa.String(ID_LENGTH),
            sa.ForeignKey("ledger_entries.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("amount_minor", sa.BigInteger, nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), server_default=func.now(), nullable=False),
        sa.Column("note", sa.String(200)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=func.now(), nullable=False
        ),
        sa.CheckConstraint("amount_minor > 0", name="positive_payment_amount"),
    )
    op.create_index("ix_ledger_payments_entry", "ledger_payments", ["entry_id", "paid_at"])


def downgrade() -> None:
    op.drop_index("ix_ledger_payments_entry", table_name="ledger_payments")
    op.drop_table("ledger_payments")
    op.drop_index("ix_ledger_source", table_name="ledger_entries")
    op.drop_index("ix_ledger_owner_party", table_name="ledger_entries")
    op.drop_index("ix_ledger_owner_state", table_name="ledger_entries")
    op.drop_table("ledger_entries")

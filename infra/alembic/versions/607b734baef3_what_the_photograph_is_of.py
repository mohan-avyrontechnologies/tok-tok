"""what the photograph is of

Revision ID: 607b734baef3
Revises: 2e704ffc96eb
Create Date: 2026-10-10 06:21:00.000000

One nullable JSONB column on `documents`, holding the identification made
when a photograph's subject is a recognisable product: brand, model,
generation, a variant guess, a confidence, and — kept apart on purpose —
what was visible versus what was inferred from it.

Stored rather than re-derived, which is the whole point. Identification
costs a vision call, and a follow-up question about the same photograph
should not pay for one again; "which variant is it" and "what does it cost"
both start from a row that was written once.

NULL for everything that is not a product photograph — a page, a screenshot,
a spreadsheet — and NULL rather than an empty object, deliberately. An empty
object would make "there is no product in this image" indistinguishable from
"this image was read before identification existed", and the code that
decides whether to ground a price question on a live search tests for the
presence of this field. An empty object would route a price question at a
photograph of a dog.

JSONB for the same reason `key_points` and `details` are: nothing queries a
field of it alone, nothing joins it across documents, and it is only ever
read beside the document it belongs to. A `products` table would be a join
on every follow-up for no benefit.

Nothing is backfilled. Existing images keep their description and their
summary and simply have no identification — re-reading every stored image
would be a vision call each, for photographs nobody has asked about.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "607b734baef3"
down_revision: str | None = "2e704ffc96eb"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("product", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    # The other half of the same feature. A question about a price is
    # answered from a live search, and both the fact that it was and the
    # sources it used have to survive a reload — otherwise reopening the
    # thread redraws a dated, cited figure as a bare assertion the file
    # appears to have made.
    #
    # `server_default` on both: these arrive on a populated table, and
    # Postgres needs its own answer for the rows written between the last
    # migration and this one.
    op.add_column(
        "document_questions",
        sa.Column(
            "grounded", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
    )
    op.add_column(
        "document_questions",
        sa.Column(
            "citations",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("document_questions", "citations")
    op.drop_column("document_questions", "grounded")
    op.drop_column("documents", "product")

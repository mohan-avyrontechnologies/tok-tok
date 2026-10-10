"""document questions, private to whoever asked

Revision ID: 2e704ffc96eb
Revises: 6d56499c5761
Create Date: 2026-10-10 05:55:35.171346

Until now a question asked of a document was answered and forgotten. That was
not an oversight — Phase 6 decided questions stay private to the person who
asked, including in a group where several members can all open the same
attachment, and storing nothing is the airtight way to achieve that. It is
also why reopening a thread showed an empty box where a conversation had
been.

So the privacy moves from "there is no row" to "the row is yours". `user_id`
on this table is not an author column, it is the access rule: every read
filters on it, and two people asking the same document the same question get
two rows that never meet.

`answer`, `found` and `quotes` are copied in flat rather than re-derived from
the chunks later. Cheaper in bytes to store the question alone and ask again
on load — and wrong, because the document can be re-read and the chunking can
change, so an answer that rewrites itself on every reload is not a record of
anything. `found` is stored for the same reason: "this file does not say" is
an ordinary outcome, and without the column a reloaded history turns every
one of them into a blank.

Both foreign keys cascade. A deleted document has nothing left to be asked
about, and a deleted account's questions are personal to it by definition
with nobody left to read them.

One index, composite, in the order the only query uses: document, then user,
then time. `user_id` first would scan every document somebody ever asked
about; filtering on `document_id` alone is the leak this table exists to
avoid, so there is deliberately no index that would make it convenient.

Nothing is backfilled. There is no history to recover — it was never written
anywhere — so this starts empty for everybody and the first question after
deploying is the first row.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "2e704ffc96eb"
down_revision: str | None = "6d56499c5761"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "document_questions",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("document_id", sa.String(length=26), nullable=False),
        sa.Column("user_id", sa.String(length=26), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        # NULL when the document did not answer, which is different from an
        # empty string — that would be a model that answered with nothing.
        sa.Column("answer", sa.Text(), nullable=True),
        sa.Column("found", sa.Boolean(), nullable=False),
        sa.Column(
            "quotes", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("fk_document_questions_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_document_questions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_questions")),
    )
    op.create_index(
        "ix_document_questions_doc_user",
        "document_questions",
        ["document_id", "user_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_document_questions_doc_user", table_name="document_questions")
    op.drop_table("document_questions")

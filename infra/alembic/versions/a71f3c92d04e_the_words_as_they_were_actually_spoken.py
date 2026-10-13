"""the words as they were actually spoken

Revision ID: a71f3c92d04e
Revises: 8c21d7e4b903
Create Date: 2026-10-13 21:40:00.000000

Two columns on `messages`, for a reversal.

Until now a spoken message was stored in the language it was spoken in, and
every other reader was shown a translation of it. That is being changed: the
stored body of a voice message becomes English, canonically, and the words
the person actually said are kept beside it.

The reasoning is about what a message *is* once it leaves the speaker. A
Telugu sentence translated into Hindi for one reader, English for another
and left alone for a third is three different documents with no agreed
original, and each translation is made from a different source. Making one
rendering canonical means every other language is produced from the same
text, and the comparison anybody actually wants — "what did they really
say?" — has one answer rather than depending on who is asking.

So `original_body` and `original_language` hold what was said, and `body`
holds the English. They are null for every typed message, which is correct
and is the common case: somebody who types in Telugu has their own words in
`body` already, and inventing an "original" that is a copy of it would make
the column mean two different things.

Null is also what makes the pair readable. `original_body IS NOT NULL` is
exactly "this was spoken and its stored form is a rendering", which is the
question both the API and the translation worker ask.

Nullable, no server_default, not indexed: nothing queries messages *by*
either column, they are only read alongside the row they belong to. Every
row that predates this has no original, which is the truth about them — they
were stored as spoken, and `body` is what was said.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a71f3c92d04e"
down_revision: str | None = "8c21d7e4b903"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("original_body", sa.Text(), nullable=True))
    op.add_column("messages", sa.Column("original_language", sa.String(length=16), nullable=True))
    # The routing row keeps its own copy, because it is the audit record of
    # what the model was given and what it produced. Reading it back from the
    # message would answer a different question — the message can be edited
    # before it is sent, and then the two legitimately differ.
    op.add_column("ai_routings", sa.Column("message_body_original", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("ai_routings", "message_body_original")
    op.drop_column("messages", "original_language")
    op.drop_column("messages", "original_body")

"""the language a message was written in

Revision ID: 8c21d7e4b903
Revises: 114fba004aa3
Create Date: 2026-10-13 09:10:00.000000

One column, for the half of the translation story that was missing.

Messages could already be translated on demand and the results cached in
`message_translations`, keyed by message and target language. What there was
no record of is the language a message *started* in. For a voice message it
could be inferred — `voice_notes.language` holds what the recogniser heard —
but a typed message had nothing, so every translation of one began by asking
the provider to work the source out, and the one case worth short-circuiting
could not be detected: a message already in the reader's language was
translated into it anyway.

That mattered little while the recogniser answered in English and every
message was English. It matters now. The speaker's own words are the record,
each reader sees the message in the language they chose, and the difference
between "these are the same language" and "I do not know" decides whether a
model is called at all.

Nullable, and the nullability is the honest state rather than an oversight.
Every row that predates this column was written without anybody declaring a
language, and backfilling a guess — English, say, because the recogniser used
to translate into it — would state as fact something nobody recorded. NULL
reads as "not declared", which makes the translator detect it, which is
exactly what happens today for those rows. The only thing that changes for
them is that it keeps happening.

No `server_default`, because the column is nullable and needs no answer for
existing rows. Not indexed: nothing queries messages *by* language, it is
only ever read alongside the row it belongs to.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8c21d7e4b903"
down_revision: str | None = "114fba004aa3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("language", sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column("messages", "language")

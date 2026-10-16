"""What was actually spoken, beside what the reading is in

Two questions the product had been answering with one column. `language` is
the chip somebody picked before they started talking — it decides which
language the summary is *written* in. It was never a claim about the audio,
and reading it as one meant a Telugu conversation recorded with the English
chip selected had an English summary above a transcript of romanised Telugu,
with nothing on the screen able to translate it: the row said English and the
chip said English, so there was by definition nothing to do.

Nullable, and null means *unknown* rather than "same as `language`". Every
recording read before this existed has no answer, and inventing one would
claim the English-chip recordings above were English conversations — which
is the mistake this column is here to stop making.

Revision ID: c47f1e9d8a22
Revises: b93f7a2c15d8
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c47f1e9d8a22"
down_revision = "b93f7a2c15d8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("recordings", sa.Column("spoken_language", sa.String(16), nullable=True))


def downgrade() -> None:
    op.drop_column("recordings", "spoken_language")

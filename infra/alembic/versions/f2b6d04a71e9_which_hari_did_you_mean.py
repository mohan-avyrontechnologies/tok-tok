"""Which Hari did you mean

Three columns and a table, for the one question the product could not ask.

A name that matched two people about equally used to be resolved by taking
the better-scoring one. That is a coin toss, and it ends with somebody else's
task on somebody's list — the single most expensive thing this product can
get wrong, because the cost lands on a person who never chose to use it. The
path before that was worse in a quieter way: the row was dropped entirely, so
a commitment said out loud left no trace at all because a name was ambiguous.

So now it asks. Which needs somewhere to keep the question, somewhere to keep
the answer, and something to answer it *with*.

## `obligations.for_text` — the question

The name as said, kept on a row that stays with whoever was speaking. It
reads "for Hari — which one? tap to pick" and chases nobody. Picking hands
the task over, which runs it through the ordinary consent gate: it lands on
their list as something to accept.

Null once settled. The shortlist of candidates is deliberately *not* stored —
contacts and aliases change, and a stored shortlist is the copy that goes
stale between the recording and the tap.

## `name_picks` — the answer

Asked once. Refusing to guess is right; asking the same question for ever is
worse than guessing, because a product that never learns the answer is not
listening. Scoped per owner, because who *I* mean by "Hari" is not who
anybody else means, and replaceable, because people change which Hari they
mostly mean and a remembered pick that could not be corrected would be a
wrong guess carrying the authority of an answer.

## `contacts.aliases` — something to answer it with

Two people called Hari with no distinguishing surname on record are an
unanswerable question every time it is asked, unless the person who knows
them has written down what they call each one: "Hari anna", "Hari from
office". `Profile.name_variants` cannot do this job — those belong to the
person named, and this is about what *this* owner says.

Separate from `contacts.nickname`, which stays what it is: a label, one
string, rendered in pickers. A label has to be a single value and a matcher
has to be a list, so one column could not be both.

Revision ID: f2b6d04a71e9
Revises: e4c0f1a92b58
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "f2b6d04a71e9"
down_revision = "e4c0f1a92b58"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("obligations", sa.Column("for_text", sa.String(length=120), nullable=True))
    op.add_column(
        "contacts",
        sa.Column(
            "aliases",
            postgresql.ARRAY(sa.String(length=120)),
            nullable=False,
            server_default="{}",
        ),
    )

    op.create_table(
        "name_picks",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("owner_id", sa.String(length=26), nullable=False),
        sa.Column("said_key", sa.String(length=120), nullable=False),
        sa.Column("user_id", sa.String(length=26), nullable=False),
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
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        # `CASCADE`, not `SET NULL`: a remembered pick pointing at a deleted
        # account is an answer that resolves to nobody, and the right
        # behaviour then is to ask again — which is exactly what the row's
        # absence produces.
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        # One answer per person per name, replaced rather than appended. See
        # the model: a pick that could not be corrected would be worse than
        # no memory at all.
        sa.UniqueConstraint("owner_id", "said_key", name="uq_name_picks_owner_said"),
    )
    op.create_index("ix_name_picks_owner_id", "name_picks", ["owner_id"])
    op.create_index("ix_name_picks_user_id", "name_picks", ["user_id"])


def downgrade() -> None:
    """Everything goes, and nothing was derived from anything.

    All three are new storage with no backfill — there was nowhere for an
    ambiguous name to be recorded before this, which is the whole point — so
    dropping them returns the database exactly to where it was. The rows lost
    are remembered picks and aliases, both of which a person can give again,
    and neither of which can be reconstructed from anything else.
    """
    op.drop_index("ix_name_picks_user_id", table_name="name_picks")
    op.drop_index("ix_name_picks_owner_id", table_name="name_picks")
    op.drop_table("name_picks")
    op.drop_column("contacts", "aliases")
    op.drop_column("obligations", "for_text")

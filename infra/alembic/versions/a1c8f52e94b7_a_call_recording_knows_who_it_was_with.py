"""A call recording knows who it was with, and who never to record

Two halves of call-aware recording's server side, both small on purpose —
the feature lives on the phone, and the server's whole job here is to not
lose what the phone learned.

## The counterparty, on the recording

`contact_user_id` when the number matched a Tok-Tok account,
`counterparty_text` for what the phone could say regardless — the phone-book
name, or just the number. Two columns because the two facts degrade
separately with the permission ladder on the device, and NULL on both is what
a meeting is, not an unknown.

SET NULL rather than CASCADE on the account link: deleting an account must
not delete another person's recording of their own call, only the pointer.

## The never-record list

`call_record_optouts`, keyed by **phone number** rather than by the contacts
table — "never record my lawyer" has to work for somebody with no Tok-Tok
account and no phone-book entry. Numbers are stored normalised (digits, one
optional leading +, see `core/phone.py`) and matched suffix-tolerantly on the
device, because the same caller arrives as "+919876543210" and "09876543210"
on the same phone in the same week.

On the account rather than the device for the reason every account-level
setting is: two phones disagreeing about who may be recorded means one of
them records somebody the other promised not to.

## Nothing to backfill

Every existing recording predates call awareness; NULL is the truth about
them. The optout table starts empty because nobody has opted anybody out yet.

Revision ID: a1c8f52e94b7
Revises: e7c1a4b92d60
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a1c8f52e94b7"
down_revision = "e7c1a4b92d60"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "recordings",
        sa.Column(
            "contact_user_id",
            sa.String(length=26),
            sa.ForeignKey("users.id", ondelete="SET NULL", name="fk_recordings_contact_user_id"),
            nullable=True,
        ),
    )
    op.add_column(
        "recordings",
        sa.Column("counterparty_text", sa.String(length=120), nullable=True),
    )

    op.create_table(
        "call_record_optouts",
        sa.Column("id", sa.String(length=26), primary_key=True),
        sa.Column(
            "owner_id",
            sa.String(length=26),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("number", sa.String(length=32), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    # Opting out twice is a no-op, not a second row — the upsert in the
    # contacts router conflicts on exactly this.
    op.create_index(
        "ux_call_optouts_owner_number",
        "call_record_optouts",
        ["owner_id", "number"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ux_call_optouts_owner_number", table_name="call_record_optouts")
    op.drop_table("call_record_optouts")
    op.drop_column("recordings", "counterparty_text")
    op.drop_constraint("fk_recordings_contact_user_id", "recordings", type_="foreignkey")
    op.drop_column("recordings", "contact_user_id")

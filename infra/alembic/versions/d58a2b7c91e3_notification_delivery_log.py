"""Why a message made a sound, or did not

One row per recipient per message, recording the whole path: what the
classifier decided, whether the app was open, which channel the push named,
what the provider answered, whether a `speak` push went out, and what the
phone did when it arrived.

Every one of those has failed at least once in this project, and each time it
was debugged by plugging a phone into a laptop. The path records itself now.

Revision ID: d58a2b7c91e3
Revises: c47f1e9d8a22
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d58a2b7c91e3"
down_revision = "c47f1e9d8a22"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notification_deliveries",
        sa.Column("id", sa.String(26), primary_key=True),
        sa.Column(
            "message_id",
            sa.String(26),
            sa.ForeignKey("messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "recipient_id",
            sa.String(26),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("category", sa.String(16)),
        sa.Column("addressed", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("announced", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("classified_at", sa.DateTime(timezone=True)),
        sa.Column("route", sa.String(16), nullable=False),
        sa.Column("push_channel", sa.String(64)),
        sa.Column("push_sent_at", sa.DateTime(timezone=True)),
        sa.Column("push_ok", sa.Boolean),
        sa.Column("push_detail", sa.Text),
        sa.Column("speak_sent_at", sa.DateTime(timezone=True)),
        sa.Column("speak_ok", sa.Boolean),
        sa.Column("speak_detail", sa.Text),
        sa.Column("received_at", sa.DateTime(timezone=True)),
        sa.Column("latency_ms", sa.Integer),
        sa.Column("client_detail", sa.Text),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
    )
    op.create_index("ix_notification_deliveries_message_id", "notification_deliveries", ["message_id"])
    # "My last twenty", which is what the health screen asks for.
    op.create_index(
        "ix_deliveries_recipient_time", "notification_deliveries", ["recipient_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_deliveries_recipient_time", table_name="notification_deliveries")
    op.drop_index("ix_notification_deliveries_message_id", table_name="notification_deliveries")
    op.drop_table("notification_deliveries")

"""Tasks: a suggestion gate, importance, and place or time triggers

The agent extracts commitments from recordings and chats, and it is wrong
sometimes. So nothing it finds acts on its own: an extraction arrives as
`suggested`, which is neither live nor terminal, and only a person's
confirmation turns it into something that can remind anybody of anything.

Everything else here hangs off that. Once confirmed, a task can be tied to a
place and an edge — on arriving, on leaving — or to a time, and when the
trigger fires it chases on a repeating interval until it is done or snoozed.
How insistent that is comes from `importance`, which has exactly two effects:
the gap between nags, and whether the night applies.

## Why these columns and not a new table

`obligations` already is this table. It was built so that "a task found in a
chat message and a task found in a meeting recording differ in `source_kind`
and in nothing else", with one state machine, one set of reminders and one
set of views. A `tasks` table beside it would be a second answer to the same
question, and the Tasks tab would have to union them.

Revision ID: a81c5e6b3f04
Revises: f3a9d1c04e77
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a81c5e6b3f04"
down_revision = "f3a9d1c04e77"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # --- how much it may insist -------------------------------------------
    op.add_column(
        "obligations",
        sa.Column(
            "importance", sa.String(length=16), nullable=False, server_default="normal"
        ),
    )

    # --- where and when it starts chasing ---------------------------------
    op.add_column(
        "obligations",
        sa.Column("trigger", sa.String(length=8), nullable=False, server_default="none"),
    )
    op.add_column("obligations", sa.Column("place_id", sa.String(length=26), nullable=True))
    op.add_column("obligations", sa.Column("place_text", sa.Text(), nullable=True))
    op.create_foreign_key(
        "fk_obligations_place",
        "obligations",
        "places",
        ["place_id"],
        ["id"],
        # Deliberately not a cascade. Deleting a saved place must not delete
        # the task that mentioned it — the task is still real, it has just
        # lost its trigger, and `is_ready_to_confirm` is what notices.
        ondelete="SET NULL",
    )

    # --- the nag loop -----------------------------------------------------
    op.add_column(
        "obligations", sa.Column("snoozed_until", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "obligations",
        sa.Column("nag_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "obligations", sa.Column("last_nag_at", sa.DateTime(timezone=True), nullable=True)
    )

    # --- the states the gate and the loop added ---------------------------
    #
    # Dropped and recreated rather than altered: Postgres has no way to widen
    # a check constraint in place.
    op.drop_constraint("obligation_valid_state", "obligations", type_="check")
    op.create_check_constraint(
        "obligation_valid_state",
        "obligations",
        "state IN ('suggested', 'waiting_for_response', 'accepted', 'promised', "
        "'due_soon', 'completed', 'overdue', 'abandoned', 'declined', "
        "'unacknowledged', 'cancelled', 'reassigned', 'nagging', 'dismissed')",
    )
    op.create_check_constraint(
        "obligation_valid_importance",
        "obligations",
        "importance IN ('normal', 'important', 'medical')",
    )
    op.create_check_constraint(
        "obligation_valid_trigger",
        "obligations",
        "trigger IN ('none', 'arrive', 'leave', 'time')",
    )
    # A place trigger with no place cannot fire, so it must not be storable.
    # In the table as well as in `is_ready_to_confirm`, because that function
    # answers "what should the UI ask for" and this answers "what may exist".
    op.create_check_constraint(
        "obligation_place_trigger_has_place",
        "obligations",
        "trigger NOT IN ('arrive', 'leave') OR place_id IS NOT NULL",
    )

    # The place sweep: when the phone reports a crossing, which of this
    # person's tasks care. Leads with the place, because that is what the
    # crossing names.
    op.create_index("ix_obligations_place_state", "obligations", ["place_id", "state"])


def downgrade() -> None:
    op.drop_index("ix_obligations_place_state", table_name="obligations")
    op.drop_constraint("obligation_place_trigger_has_place", "obligations", type_="check")
    op.drop_constraint("obligation_valid_trigger", "obligations", type_="check")
    op.drop_constraint("obligation_valid_importance", "obligations", type_="check")

    # Anything in one of the new states has to go somewhere the old constraint
    # allows, or recreating it fails. `suggested` and `dismissed` become
    # `cancelled`: nothing was done in either case, and `cancelled` is the old
    # vocabulary's word for an obligation that ended without being completed.
    # `nagging` becomes `accepted`, which is where a snooze would have put it.
    op.execute("UPDATE obligations SET state = 'cancelled' WHERE state IN ('suggested', 'dismissed')")
    op.execute("UPDATE obligations SET state = 'accepted' WHERE state = 'nagging'")

    op.drop_constraint("obligation_valid_state", "obligations", type_="check")
    op.create_check_constraint(
        "obligation_valid_state",
        "obligations",
        "state IN ('waiting_for_response', 'accepted', 'promised', 'due_soon', "
        "'completed', 'overdue', 'abandoned', 'declined', 'unacknowledged', "
        "'cancelled', 'reassigned')",
    )

    op.drop_constraint("fk_obligations_place", "obligations", type_="foreignkey")
    op.drop_column("obligations", "last_nag_at")
    op.drop_column("obligations", "nag_count")
    op.drop_column("obligations", "snoozed_until")
    op.drop_column("obligations", "place_text")
    op.drop_column("obligations", "place_id")
    op.drop_column("obligations", "trigger")
    op.drop_column("obligations", "importance")

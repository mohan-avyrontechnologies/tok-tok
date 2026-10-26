"""Nothing waits to be confirmed

The confirmation gate is gone: every commitment heard in a recording or a
chat becomes a task immediately, and the "To confirm" section it fed has
been removed from the app.

Which leaves the rows already sitting in `suggested`. Nothing creates them
any more and nothing displays them, so without this they would be live data
with no way to see it — invisible, un-actionable, and still counted by
anything that walks the table.

So they become what they would be if they arrived today: live, and marked as
having been added without anybody being asked. That marking is what gives
them the "Added: …" line, the undo and the "Not a task" action on the row,
which is exactly the treatment the card used to provide and the reason it is
safe to remove.

`accepted` rather than `promised`: a suggestion was never agreed to, and
`accepted` is the state this product uses for "it is yours and nothing is
scheduled yet". `auto_created_at` is set to when the row was made rather than
to now, because that is when the product decided, and the undo rule reads the
state and the reminder count — not the age.

A no-op in production, where the count was zero when this was written. It
exists for the gap between writing and deploying, for every other
environment, and because leaving an unreachable state half-populated is how a
table acquires rows nobody can explain a year later.

Revision ID: d8f41b60c293
Revises: c7e35a91d268
"""

from __future__ import annotations

from alembic import op

revision = "d8f41b60c293"
down_revision = "c7e35a91d268"
branch_labels = None
depends_on = None

PROMOTE = """
    UPDATE obligations
       SET state = 'accepted',
           auto_created_at = COALESCE(auto_created_at, created_at),
           updated_at = now()
     WHERE state = 'suggested'
       AND deleted_at IS NULL
"""

#: Deleted suggestions are left alone.
#:
#: They are invisible either way, and promoting one would be reviving
#: something somebody threw away — the one direction this must not go.
DROP_THE_REST = """
    UPDATE obligations
       SET state = 'dismissed', updated_at = now()
     WHERE state = 'suggested'
       AND deleted_at IS NOT NULL
"""


def upgrade() -> None:
    connection = op.get_bind()
    promoted = connection.exec_driver_sql(PROMOTE).rowcount
    closed = connection.exec_driver_sql(DROP_THE_REST).rowcount
    print(f"suggestions: {promoted} made live, {closed} closed")  # noqa: T201


def downgrade() -> None:
    """Nothing.

    There is no way to tell a promoted suggestion from a task that was
    always live — which is the point of promoting it — and guessing would
    hide real tasks behind a section that no longer exists.
    """

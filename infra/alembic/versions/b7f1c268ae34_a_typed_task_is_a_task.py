"""A typed task is a task

Typing "Call the bank" into the Notes box answered "When would you like to be
reminded?". The recorded path had been creating plain timeless tasks all
along, so one thing had two rules — and the typed rule asked for something
the person did not have and, since open tasks started reminding by
themselves, no longer needed to supply.

The parser fix is code. This migration is the one thing it needed from the
database: somewhere to put the row.

## Why `typed` and not `reminder`

A typed task could have been stored as `source_kind = 'reminder'`, and that
would have been a bug with a long fuse. `/v1/reminders` selects on exactly
that value — see `modules/reminders/facade.py` — and `ReminderOut.due_at` is
not nullable. A timeless row would have been selected by that surface and
then failed to serialise, turning every reminder list request into a 500 for
anybody who had written one task down.

A task is not a reminder that forgot its time. It is a different row with a
different shape, and the source column is where that is recorded.

## Why there is nothing to backfill

Nothing could previously create one of these: the typed path either produced
a reminder with a time or asked a question. So there is no existing row with
a timeless shape sitting under the wrong source — which is the one thing
worth checking before widening a constraint rather than rewriting data.

Revision ID: b7f1c268ae34
Revises: a9e3c5d14f07
"""

from __future__ import annotations

from alembic import op

revision = "b7f1c268ae34"
down_revision = "a9e3c5d14f07"
branch_labels = None
depends_on = None

#: The five that were allowed, and `typed` making six.
WAS = "source_kind IN ('message', 'recording', 'document', 'ledger', 'reminder')"
NOW = "source_kind IN ('message', 'recording', 'document', 'ledger', 'reminder', 'typed')"


#: The bare name. Both calls below apply the `ck_obligations_` prefix for
#: themselves, from the metadata naming convention — so handing either of
#: them the full name produces `ck_obligations_ck_obligations_…` and fails on
#: a constraint that does not exist.
NAME = "obligation_valid_source"


def upgrade() -> None:
    op.drop_constraint(NAME, "obligations", type_="check")
    op.create_check_constraint(NAME, "obligations", NOW)


def downgrade() -> None:
    """Narrowing it again, which means deciding what to do with the rows.

    Any `typed` row would violate the old constraint, so it cannot simply be
    put back. They are rewritten to `reminder` rather than deleted — somebody
    typed those, they are real work, and losing a person's task list to a
    schema rollback is the worst available outcome.

    That does mean a downgraded deploy can serve a timeless row to
    `/v1/reminders`, which is the failure this source value exists to
    prevent. It is the lesser problem: a list that errors is visible and
    fixable by rolling forward again, and a deleted task is neither.
    """
    op.execute("UPDATE obligations SET source_kind = 'reminder' WHERE source_kind = 'typed'")
    op.drop_constraint(NAME, "obligations", type_="check")
    op.create_check_constraint(NAME, "obligations", WAS)

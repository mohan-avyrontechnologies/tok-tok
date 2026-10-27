"""A name in two halves, and a guess that says it is one

One `display_name` was enough while a name was only ever shown. It stopped
being enough when two of them had to be told apart: "Hari" against an address
book holding two Haris has nothing to choose with, and the product's answer
was to pick the better-scoring one — a coin toss wearing a confidence
percentage.

So the name splits. The first half is what gets displayed; the full name is
what makes "Hari Prasad" decisive. See `toktok/core/person_names.py`.

## The backfill is a guess, and says so

Every existing row has one string, and the rule is to cut it at the first
space. That is right far more often than it is wrong for the names this
product sees, and the two ways it goes wrong cannot be fixed from here:

    "Abhilash Kumar"    -> "Abhilash" + "Kumar"        correct
    "Mary Jane Watson"  -> "Mary"     + "Jane Watson"  wrong half
    "Reddy Hari"        -> "Reddy"    + "Hari"         reversed

Which is why `names_confirmed_at` is left null for every backfilled row. Null
means nobody has checked, the client asks once, and until then the full name
is a guess that is *labelled* a guess. That distinction is the whole point of
the column: the full name is a matching surface now, so an unchecked split is
not a cosmetic oddity — it is what two people get told apart by.

## display_name is left alone

Deliberately, and this migration is the one place it would be tempting not
to. The rule going forward is `display_name = first_name`, so "Abhilash
Kumar" ought to become "Abhilash" — but doing it here renames every existing
account in one transaction, in the same deploy that introduces the prompt
asking whether the split was even right. Somebody would open the app to find
themselves renamed on the strength of a guess they had not been shown.

So the rename happens when the person confirms. `_rename` in
`modules/users/service.py` derives `display_name` from the halves on every
write, so the first confirmation settles it — and an account that is never
confirmed keeps the name it has always had, which is the safe end to fail at.

## The full name joins the matching surfaces

`name_variants` is what the resolver searches. A backfilled row has only its
`display_name` there, so adding the two halves as a *variant* is what makes
the full name matchable at all — without it the column would exist and change
nothing. Appended rather than replacing, because variants somebody added by
hand are the ways their name is really said.

Revision ID: e4c0f1a92b58
Revises: d8f41b60c293
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e4c0f1a92b58"
down_revision = "d8f41b60c293"
branch_labels = None
depends_on = None


#: Cut at the first space, in SQL.
#:
#: Done in the database rather than by reading every profile into Python and
#: writing it back. One statement, one pass, no risk of a half-migrated table
#: if the process dies in the middle — and the rule is simple enough to say
#: in SQL without becoming unreadable, which is the line for this.
#:
#: `split_part` on a name with no space returns the whole string for part 1
#: and '' for part 2, which is why the last name is nullified explicitly:
#: `''` and NULL mean different things here, and only one of them is "this
#: person has one name".
SPLIT = """
    UPDATE profiles
       SET first_name = split_part(btrim(display_name), ' ', 1),
           last_name = NULLIF(
               btrim(substring(btrim(display_name) FROM position(' ' IN btrim(display_name)) + 1)),
               ''
           )
     WHERE btrim(display_name) <> ''
"""

#: A name with no space at all.
#:
#: `position` returns 0 when there is no space, and `substring FROM 1` would
#: then return the whole name — so "Madonna" would come out as first
#: "Madonna", last "Madonna". Handled separately rather than with a CASE
#: inside the statement above, because the nested `position` call reads badly
#: enough once.
ONE_WORD = """
    UPDATE profiles
       SET last_name = NULL
     WHERE position(' ' IN btrim(display_name)) = 0
"""

#: The full name, as something the resolver can match on.
#:
#: Only where it differs from the display name and is not already there — for
#: a one-word name the two are equal and appending it would put a duplicate
#: in the array for no gain.
#:
#: Cast to `varchar[]` explicitly, both sides. `ARRAY[...]` over concatenated
#: columns is `text[]`, the column is `character varying(120)[]`, and
#: Postgres has no `varchar[] @> text[]` — so without the casts this fails at
#: `@>` with "operator does not exist", which is a migration that aborts the
#: whole upgrade rather than one that does the wrong thing.
ADD_SURFACE = """
    UPDATE profiles
       SET name_variants =
               name_variants || ARRAY[first_name || ' ' || last_name]::varchar[]
     WHERE last_name IS NOT NULL
       AND NOT (name_variants @> ARRAY[first_name || ' ' || last_name]::varchar[])
"""


def upgrade() -> None:
    op.add_column(
        "profiles",
        sa.Column("first_name", sa.String(length=60), nullable=False, server_default=""),
    )
    op.add_column("profiles", sa.Column("last_name", sa.String(length=60), nullable=True))
    op.add_column(
        "profiles",
        sa.Column("names_confirmed_at", sa.DateTime(timezone=True), nullable=True),
    )

    connection = op.get_bind()
    split = connection.exec_driver_sql(SPLIT).rowcount
    connection.exec_driver_sql(ONE_WORD)
    surfaced = connection.exec_driver_sql(ADD_SURFACE).rowcount
    print(f"names: {split} split, {surfaced} full names added as a surface")  # noqa: T201


def downgrade() -> None:
    """The columns go; the variants stay.

    Dropping the three columns is clean — `display_name` was never touched,
    so every account reads exactly as it did before. The appended full names
    are left in `name_variants` on purpose: by the time anybody runs this,
    some of them will have been edited by hand, and there is no way to tell
    those from the ones this migration added. Leaving a correct extra
    spelling in a list of spellings costs nothing; deleting one somebody
    typed costs them the only copy.
    """
    op.drop_column("profiles", "names_confirmed_at")
    op.drop_column("profiles", "last_name")
    op.drop_column("profiles", "first_name")

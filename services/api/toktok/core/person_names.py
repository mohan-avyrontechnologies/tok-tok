"""A person's name in two halves, and what each half is for.

One `display_name` was enough while names were only ever shown. It stopped
being enough the moment two of them had to be told apart: a recording that
says "Hari" against an address book holding two Haris has nothing to choose
with, and the product's answer was to pick the better-scoring one — which is
a coin toss wearing a confidence percentage.

So a name is stored as it is given: first and last, separately.

## What each half does

**First name is the display name.** It is what a row says, what a
notification says, what a chip in a picker says. Nobody wants to read "Hari
Prasad Reddy" nine times down a list of tasks, and the second half adds
nothing when there is only one Hari in the room.

**The full name is for telling people apart.** It is a matching surface, not
a label: "Hari Prasad" spoken against Hari Prasad and Hari Kumar is decisive
where "Hari" cannot be. And it is what the "which one?" picker shows, because
that is the one moment the extra words are the entire point.

So the two halves are not two fields on a form that happen to be stored
apart. They are the display label and the disambiguator, and keeping them in
one string meant the product had neither reliably.

## Splitting an existing name

Every account predates this and has one string. Splitting on the first space
is the rule, and it is right far more often than it is wrong for the names
this product sees — but it is a guess, and the two ways it goes wrong are
unfixable from here:

  "Abhilash Kumar"        -> first "Abhilash", last "Kumar"        correct
  "Mary Jane Watson"      -> first "Mary",     last "Jane Watson"  wrong half
  "Reddy Hari"            -> first "Reddy",    last "Hari"         reversed

Which is why the guess is not the end of it: `names_confirmed_at` stays null
until the person has seen the split and said yes, and they are asked once.
A guess that announces itself is a different thing from a guess that does
not — the first costs one tap, and the second is a name nobody can explain.

## No honorifics, no normalising

Nothing here strips "Mr" or "garu" or lowercases anything. That is
`core/resolver.py`'s job, and it does it to a *copy* at match time. A name is
stored the way its owner wrote it, because it is theirs and because the
original is the only version that can be shown back to them.
"""

from __future__ import annotations

#: The longest either half may be.
#:
#: Half of `display_name`'s 120 rather than the whole of it, so that a name
#: split into two 120s cannot produce a full name that no longer fits the
#: column it is compared against.
MAX_HALF = 60


def split_one_name(whole: str | None) -> tuple[str, str | None]:
    """One name string, as the two halves it probably is.

    The first word is the first name and everything after it is the last.
    Returns `None` for the second half when there is no second half — a
    person with one name has one name, and inventing an empty string for
    the other would make "no last name" and "a last name we lost" look the
    same in the database.

    Collapses runs of whitespace, because "Abhilash  Kumar" pasted out of a
    spreadsheet is not a different person from "Abhilash Kumar".

    Returns `("", None)` for nothing at all. The caller decides whether that
    is allowed; registration refuses it and the migration cannot encounter
    it, because `display_name` is already NOT NULL.
    """
    words = (whole or "").split()
    if not words:
        return "", None
    first = words[0][:MAX_HALF]
    rest = " ".join(words[1:])[:MAX_HALF]
    return first, rest or None


def full_name(first: str | None, last: str | None) -> str:
    """Both halves, for matching against and for showing in the picker.

    Computed rather than stored. A stored copy is a third place a name lives
    and the one that silently goes stale: somebody corrects their surname,
    two of the three update, and the resolver keeps matching the old one for
    as long as nobody looks.
    """
    halves = [half.strip() for half in (first, last) if half and half.strip()]
    return " ".join(halves)


def display_from(first: str | None, last: str | None) -> str:
    """What to show, given the two halves.

    The first name, and the full name only when there is no first — which
    happens for a row whose split produced nothing, and is a bug rather than
    a case, but a blank label on a message is worse than a long one.
    """
    shown = (first or "").strip()
    return shown or full_name(first, last)

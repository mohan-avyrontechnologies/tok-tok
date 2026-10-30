"""Phone numbers, as equality rather than as strings.

The same caller shows up as "+91 98765 43210" in the phone book,
"09876543210" in the call log, and "9876543210" on the broadcast — one
person, three spellings, and a never-record promise that only matched one of
them would be a promise kept a third of the time.

Deliberately not a libphonenumber import. Full parsing needs region metadata
and a dependency the size of this module's whole purpose; the two operations
below are what call recording actually requires, and both are checkable in a
unit test without any of that.
"""

from __future__ import annotations

#: How many trailing digits two numbers must share to be the same line.
#:
#: Ten is the Indian subscriber number and the longest national significant
#: number in most plans. Matching on fewer invites collisions — the last
#: seven digits of two different mobiles coincide often enough to matter on a
#: list whose job is "never".
SUFFIX_DIGITS = 10


def normalise_number(raw: str | None) -> str:
    """Digits only, keeping one leading ``+`` when present.

    Everything people and platforms decorate numbers with — spaces, dashes,
    dots, parentheses — is formatting, not identity. The leading ``+`` is
    kept because it is the one character that *is* identity: it says the
    country code follows, which "00" prefixes and bare national numbers do
    not.
    """
    if not raw:
        return ""
    stripped = raw.strip()
    plus = "+" if stripped.startswith("+") else ""
    digits = "".join(ch for ch in stripped if ch.isdigit())
    return f"{plus}{digits}" if digits else ""


def numbers_match(a: str | None, b: str | None) -> bool:
    """Whether two spellings plausibly name the same line.

    Exact after normalisation, or — when both carry at least
    ``SUFFIX_DIGITS`` digits — equal on that suffix, which is what makes
    "+919876543210" and "09876543210" the same caller.

    Empty never matches anything, including another empty: a never-record
    entry with no number recorded must not suppress recording of every
    unidentified call.
    """
    left = normalise_number(a)
    right = normalise_number(b)
    if not left or not right:
        return False
    if left == right:
        return True
    left_digits = left.lstrip("+")
    right_digits = right.lstrip("+")
    if len(left_digits) >= SUFFIX_DIGITS and len(right_digits) >= SUFFIX_DIGITS:
        return left_digits[-SUFFIX_DIGITS:] == right_digits[-SUFFIX_DIGITS:]
    return False

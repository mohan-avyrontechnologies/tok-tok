"""Which script a piece of text is actually written in.

A mechanical check, and it exists because the product kept *trusting* claims
about language that nothing had verified.

`recording.language` is the chip somebody picked before they started talking —
a request, not a fact about what came back. `spoken_language` is a model's
opinion about audio. Both were read as though they were established, and both
produced the same class of bug: a Telugu conversation recorded with the
English chip whose summary came back in Hindi, stored as English, and
therefore never translated because the row already "was" English.

A script is the one thing here that can be settled without asking anybody.
Telugu is written in Telugu characters and Hindi in Devanagari, and a string
of either is identifiable from its code points alone. So: ask the model for a
language, then check the answer against the characters, and believe the
characters.

## What this cannot do

Tell Hindi from Marathi — both are Devanagari. Tell romanised Telugu from
romanised Hindi — both are Latin. So this narrows rather than decides, and
every caller is written to treat a Latin result as "no information" rather
than as English. That asymmetry is the whole subtlety: a Telugu transcript in
Telugu script *proves* the claim "this is Hindi" wrong, while the same
transcript romanised proves nothing at all.
"""

from __future__ import annotations

import unicodedata

#: ISO 15924 codes, which is what `core/languages.py` records per language.
LATIN = "Latn"
DEVANAGARI = "Deva"
TELUGU = "Telu"

#: Unicode block ranges, by script. Only the scripts the product has
#: languages for, plus the neighbouring Indic blocks a recogniser confuses
#: them with — Kannada and Tamil are close enough to Telugu on screen that a
#: wrong one should read as "an Indic script that is not Devanagari" rather
#: than as unknown.
_RANGES: tuple[tuple[int, int, str], ...] = (
    (0x0041, 0x005A, LATIN),
    (0x0061, 0x007A, LATIN),
    (0x00C0, 0x024F, LATIN),
    (0x0900, 0x097F, DEVANAGARI),
    (0x0C00, 0x0C7F, TELUGU),
    (0x0C80, 0x0CFF, "Knda"),
    (0x0B80, 0x0BFF, "Taml"),
    (0x0D00, 0x0D7F, "Mlym"),
    (0x0980, 0x09FF, "Beng"),
    (0x0A00, 0x0A7F, "Guru"),
    (0x0A80, 0x0AFF, "Gujr"),
    (0x0600, 0x06FF, "Arab"),
)

#: The Indic scripts, which are mutually exclusive in a way that Latin is not.
#:
#: Text in one of these is positive evidence about which language it is;
#: Latin text is evidence about nothing, because every language here can be
#: romanised.
INDIC = frozenset({DEVANAGARI, TELUGU, "Knda", "Taml", "Mlym", "Beng", "Guru", "Gujr"})

#: How much of the letters have to agree before a string is called one script.
#:
#: Not a majority — a two-thirds threshold. A sentence is routinely a mix: an
#: English summary of a Telugu meeting names people and places, and Devanagari
#: prose carries "Friday" and "₹2000" in Latin digits. The question this
#: answers is "what is this written in", and a third of it being something
#: else does not change the answer.
DOMINANT = 2 / 3


def scripts_in(text: str | None) -> dict[str, int]:
    """How many letters of each script a string contains.

    Letters only: digits, punctuation, spaces, emoji and currency symbols are
    script-neutral and counting them would make "₹2,000" look like a Latin
    sentence. `unicodedata.category` is what tells them apart, rather than a
    list of characters to ignore that would be wrong for the next language.
    """
    found: dict[str, int] = {}
    for character in text or "":
        if not unicodedata.category(character).startswith("L"):
            continue
        point = ord(character)
        for start, end, script in _RANGES:
            if start <= point <= end:
                found[script] = found.get(script, 0) + 1
                break
    return found


def script_of(text: str | None) -> str | None:
    """The one script this text is written in, or None if there is no clear one.

    None covers three different situations that the callers all treat the same
    way — nothing to go on: an empty string, a string with no letters at all
    ("₹2,000"), and a genuine half-and-half mixture. A caller that wants to
    know *which* of those it is should use `scripts_in`.
    """
    counts = scripts_in(text)
    total = sum(counts.values())
    if not total:
        return None
    script, count = max(counts.items(), key=lambda pair: pair[1])
    return script if count / total >= DOMINANT else None


def is_mixed(text: str | None, *, expected: str) -> bool:
    """Whether this text would be unreadable to somebody reading `expected`.

    The question a reader actually has. "Give ₹2000 to దినేశ" is not
    unreadable because of the rupee sign — it is unreadable because one of
    the words is in characters they cannot read at all, and the same sentence
    with "Dinesh" is fine.

    ## Two rules, because the two directions are not symmetrical

    **A single letter from another Indic script is enough.** Not a
    proportion: a reader of English cannot read any of "దినేశ", and a
    two-thirds threshold passed that string because "Give … to" outvoted it.
    That was this function's first version and it failed the exact bug it was
    written for.

    **Latin inside an Indic field is judged by weight.** Devanagari prose
    that leaves one name or a brand in Latin is ordinary and readable;
    Devanagari prose that is *entirely* Latin letters is romanised Hindi,
    which is the other reported bug. So the expected script still has to
    account for most of the letters.
    """
    counts = scripts_in(text)
    total = sum(counts.values())
    if not total:
        return False
    if any(script in INDIC and script != expected for script in counts):
        return True
    return counts.get(expected, 0) / total < DOMINANT


def contradicts(text: str | None, *, claimed_script: str) -> bool:
    """Whether the characters disprove a claim about this text's language.

    True only on positive evidence, which is the point. A Telugu transcript in
    Telugu characters contradicts "this is Hindi". The same transcript
    romanised contradicts nothing — every language here can be written in
    Latin letters, and treating Latin as evidence would reject a perfectly
    good claim about romanised speech, which is most of what the recogniser
    returns.

    So: both scripts have to be Indic, and they have to differ.
    """
    found = script_of(text)
    if found is None or claimed_script not in INDIC or found not in INDIC:
        return False
    return found != claimed_script

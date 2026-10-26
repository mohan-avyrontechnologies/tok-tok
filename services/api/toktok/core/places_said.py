"""The places a sentence names, told apart by what each one is for.

    "When I'm going back home, remind me to meet my friend Rahul near Aminpur"

Three different places are implied by that sentence and only one of them is
where the reminder should fire.

**Aminpur** is the meeting place. It is where the person will be when they
want to be reminded, and it is the one a fence goes around.

**Home** is the destination of a journey. It is context — it says *when* the
meeting is expected to happen — and putting the fence there would produce a
reminder that goes off in the kitchen about somebody fifteen kilometres away.

**Hyderabad**, where the speaker happens to be standing, is named nowhere in
the sentence and is not a candidate for anything. It is the *context for the
search*: it is how "Aminpur" resolves to the suburb near them rather than to
a village in another state. Using it as the place itself is the mistake this
module exists to make impossible — there is no code path here that can return
the speaker's own position.

## Why the destination is kept at all

Because Android cannot express the condition the sentence actually states.
A geofence answers "are they near this circle"; it has no notion of heading,
route or destination, so "while going home" is not a trigger anywhere in this
product. Dropping it would silently narrow the reminder to "near Aminpur,
ever" — which is what will be set — so it is carried as words beside the task
and shown, and the person can see exactly what was and was not understood.

## Why `at` is the difficult preposition

"near", "around" and "outside" are spatial and nothing else. "at" is both
spatial and temporal, and "remind me at 6" must not be read as a place called
6. So `at` is accepted only when what follows does not look like a time, and
the list of things that look like a time is deliberately long — a false place
is a reminder that never fires, which is worse than a missed one that at
least asks.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: Prepositions that can only be about space.
#:
#: "by" is absent on purpose: "by Friday" and "by the station" are both common
#: and the first is a deadline. Losing a few real places is the right side to
#: err on — the person can still name the place in the picker.
SPATIAL = ("near", "around", "outside", "close to", "next to", "in front of", "beside")

#: Words that mean a place without naming one.
#:
#: Kept apart from proper names because they resolve differently: these point
#: at somewhere this person has saved, and a geocoder would answer "home" with
#: a suburb in Michigan. See `points_at_a_saved_place`.
HOME_WORDS = ("home", "my home", "my house", "the house", "my place")
OFFICE_WORDS = ("the office", "my office", "office", "work", "my work")

#: What must not be read as a place name after "at".
#:
#: Times, days and relative words. Long on purpose: a wrongly-read place is a
#: reminder that waits at a fence nobody will ever cross, and silence is the
#: one failure mode this product cannot afford.
_NOT_A_PLACE = (
    "am",
    "pm",
    "noon",
    "midnight",
    "midday",
    "o'clock",
    "oclock",
    "today",
    "tomorrow",
    "tonight",
    "yesterday",
    "morning",
    "afternoon",
    "evening",
    "night",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
    "next",
    "this",
    "last",
    "every",
    "least",
    "once",
    "half",
    # "the" and "that" are deliberately absent, which took three failing
    # tests to get right. They were here to stop `at the …` being read as a
    # place — but `_AT_PLACE` is case-sensitive and already refuses a
    # lowercase word, so they were doing nothing there while quietly
    # rejecting "the office" and "the station", which are places.
    "quarter",
    "sharp",
    "around",
    "about",
    "exactly",
)

#: A proper name that could be a place: "Aminpur", "High-Tech City",
#: "Bank of India".
#:
#: Case-sensitive, and that is load-bearing rather than incidental. Each word
#: after the first must also start with a capital, which is the only thing
#: stopping the name running on into the rest of the sentence — "near
#: High-Tech City to call the bank" has to yield "High-Tech City" and not
#: "High-Tech City to call the".
#:
#: Making this case-insensitive, to cope with a recogniser that does not
#: always capitalise, turned it into "any run of words" and produced exactly
#: that: three tests failed with names like "home to take the tablets". The
#: lowercase cases are covered by the closed list below instead, which cannot
#: over-match because it is a list.
_PROPER = r"(?:[A-Z][\w'\-]*(?:\s+(?:of|the|de)\s+[A-Z][\w'\-]*|\s+[A-Z][\w'\-]*){0,3})"

_SPATIAL_ALT = "|".join(re.escape(word) for word in SPATIAL)
#: The common nouns, longest first so "my office" wins over "office".
_COMMON_ALT = "|".join(
    re.escape(word) for word in sorted({*HOME_WORDS, *OFFICE_WORDS}, key=len, reverse=True)
)

#: Either kind of name: a proper noun as written, or a common one in any case.
#:
#: The scoped `(?i:…)` is what keeps those two rules apart inside one pattern.
#: A global `re.IGNORECASE` would apply to `_PROPER` as well, which is the
#: mistake described above.
_PLACE_NAME = rf"(?P<name>{_PROPER}|(?i:{_COMMON_ALT}))"

#: "near Aminpur", "outside the office", "close to Manikonda".
#:
#: The preposition is matched case-insensitively and the name is not.
_SPATIAL_PLACE = re.compile(rf"\b(?i:{_SPATIAL_ALT})\s+{_PLACE_NAME}\b")

#: "at Aminpur", "in Manikonda" — only when a capitalised name follows.
#:
#: No common nouns here, and no case folding anywhere: a capital is the only
#: thing distinguishing "at Kondapur" from "at noon" without enumerating
#: every way of saying a time. "at home" is lost to that and is worth losing
#: — it is said far less often than "at six".
_AT_PLACE = re.compile(rf"\b(?:at|in)\s+(?P<name>{_PROPER})\b")

#: "when I'm going back home", "on the way to the office", "when I reach
#: Manikonda", "while heading home".
_JOURNEY = re.compile(
    r"\b(?i:"
    r"when\s+(?:i\s*am|i'm|im|i)\s+(?:going|heading|driving|walking|on\s+my\s+way)"
    r"(?:\s+back)?(?:\s+to)?"
    r"|on\s+(?:the|my)\s+way(?:\s+back)?(?:\s+to)?"
    r"|while\s+(?:going|heading|driving)(?:\s+back)?(?:\s+to)?"
    r"|when\s+i\s+(?:reach|get(?:\s+back)?(?:\s+to)?|arrive\s+at|am\s+back\s+(?:at|in))"
    r"|once\s+i\s+(?:reach|get(?:\s+back)?(?:\s+to)?|am\s+back\s+(?:at|in))"
    r")\s+" + _PLACE_NAME + r"\b"
)


@dataclass(frozen=True, slots=True)
class PlacesSaid:
    """What one sentence said about where.

    `meeting_place` is where the reminder fires. `heading_to` is the journey
    it is expected to happen on, which no trigger can express and which is
    therefore kept as words rather than acted on.

    The spans are what let the caller cut these phrases out of the title, so
    "meet my friend Rahul" does not come out as "meet my friend Rahul near
    Aminpur when I'm going back home".
    """

    meeting_place: str = ""
    heading_to: str = ""
    meeting_span: tuple[int, int] | None = None
    journey_span: tuple[int, int] | None = None

    @property
    def fires_at(self) -> str:
        """The place a fence should watch.

        The meeting place when one was named, and otherwise the destination.
        "Remind me when I get home to take the tablets" names only a journey,
        and arriving home *is* the moment — so the destination is the trigger
        there, and only there.
        """
        return self.meeting_place or self.heading_to

    @property
    def names_somewhere(self) -> bool:
        return bool(self.fires_at)


def _looks_like_a_time(name: str) -> bool:
    first = name.strip().split()[0].lower() if name.strip() else ""
    return first in _NOT_A_PLACE or first.isdigit()


def read_places(text: str) -> PlacesSaid:
    """Read the places out of a sentence.

    The order is the priority. A spatial phrase is the most certain statement
    of where something should happen, so it is read first and it wins: a
    sentence with both — "near Aminpur when I'm going home" — fires at
    Aminpur, which is the whole distinction this module is for.
    """
    said = (text or "").strip()
    if not said:
        return PlacesSaid()

    journey = _JOURNEY.search(said)
    journey_name = ""
    journey_span: tuple[int, int] | None = None
    if journey is not None:
        candidate = (journey.group("name") or "").strip()
        if candidate and not _looks_like_a_time(candidate):
            journey_name = candidate
            journey_span = journey.span()

    # Searched outside the journey clause, so "on the way to the office" does
    # not also offer "the office" as the meeting place. The clause states a
    # destination; the meeting place is whatever is said elsewhere.
    elsewhere = said
    if journey_span is not None:
        start, end = journey_span
        elsewhere = said[:start] + (" " * (end - start)) + said[end:]

    meeting_name = ""
    meeting_span: tuple[int, int] | None = None
    spatial = _SPATIAL_PLACE.search(elsewhere)
    if spatial is not None and not _looks_like_a_time(spatial.group("name") or ""):
        meeting_name = (spatial.group("name") or "").strip()
        meeting_span = spatial.span()
    else:
        loose = _AT_PLACE.search(elsewhere)
        if loose is not None and not _looks_like_a_time(loose.group("name") or ""):
            meeting_name = (loose.group("name") or "").strip()
            meeting_span = loose.span()

    return PlacesSaid(
        meeting_place=meeting_name,
        heading_to=journey_name,
        meeting_span=meeting_span,
        journey_span=journey_span,
    )


def points_at_a_saved_place(name: str) -> str | None:
    """Whether this name means somewhere the person has saved, and which.

    "home" is not a geocoding question. Sent to a geocoder it comes back with
    a town in Michigan and a village in Pakistan, and the right answer is on
    this person's own places list. Returns the place `kind` to look for, or
    None for a name that should be geocoded.
    """
    tidy = " ".join((name or "").strip().casefold().split())
    if not tidy:
        return None
    if tidy in HOME_WORDS:
        return "home"
    if tidy in OFFICE_WORDS:
        return "office"
    return None

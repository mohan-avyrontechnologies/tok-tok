"""Turning a place somebody *said* into a place a fence can watch.

"Meet Hari at Manikonda" is the case this exists for, and it had no answer at
all: nothing in the product could turn a name into a coordinate, so a task
that named somewhere unsaved could never fire anywhere.

The rules here are the agreed shape of that feature, and three of them are
deliberate reversals of the obvious design.

## A mentioned place is not a saved place

Manikonda must not appear in the Places screen beside home and office. Those
two are places somebody deliberately set up; a locality that came out of one
sentence is a detail of the task that named it. A Places screen that filled
up with every word anybody said would stop being a list of *your* places —
and the one list a person curates by hand is the one that has to stay short.

So a mentioned place is a place with a different `kind`, invisible to the
listing, and it is promoted to a real saved place only when a *second* task
names it. Twice is the evidence; once is a coincidence.

## Asking once beats guessing well

"Ask only if the geocoder is ambiguous" sounds better and is worse. For
Indian locality names a free geocoder returns several plausible answers
almost every time — Manikonda is a neighbourhood in Hyderabad and also a
village elsewhere — so "only if ambiguous" means asking nearly always, with
the asking dressed up as an exception. One confirmation, with a pin on a map,
remembered for ever, is both more honest and less work for the person.

Remembered *per person and per word*: the next task that says "Manikonda"
uses the answer already given and asks nothing. That is what makes one
confirmation acceptable.

## The words must not promise punctuality

Android's geofencing is not punctual — on the test device it delivered the
same crossing twice, 52 seconds apart — and a 500 m fence in traffic can fire
a minute late. "You need to meet Hari" survives that. "Alert me exactly as I
pass Manikonda" does not, and must not be offered. `NEAR_WORDING` is the
phrasing every surface uses, so the promise is made in one place.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass

#: The `kind` a place gets when it came out of something somebody said.
#:
#: A value on the existing table rather than a second table. A fence watches a
#: `Place`, the obligation's `place_id` points at a `Place`, and the sweep
#: joins `Place` — a parallel table would mean teaching all three about a
#: second kind of place, to express something that is one column.
MENTIONED = "mentioned"

#: The place somebody lives, which is the one every other guess falls back to.
#:
#: Named here rather than written as a literal at each call site because two
#: of them are decisions rather than filters: `points_at_a_saved_place` maps
#: the word "home" onto it, and `PlaceNaming.bias_for` uses it as the centre
#: of a search when there is no phone to ask.
HOME = "home"

#: What a mentioned place is promoted to on its second use. The ordinary kind,
#: which is exactly the point: by then it is a place this person actually
#: goes.
SAVED = "custom"

#: How many times a name has to be used before the place is promoted.
PROMOTE_AT = 2

#: How a place-triggered task is described, everywhere.
#:
#: One constant because it is a promise about accuracy, and a promise made in
#: three different wordings is three different promises. "Near" and "around"
#: are survivable by a fence that fires a minute late; "as you pass" and "the
#: moment you arrive" are not.
NEAR_WORDING = "when you are near"

#: The radius a mentioned place gets, in metres.
#:
#: Larger than the 150 m a phone-position place gets, and the reason is the
#: nature of the thing: "Manikonda" is a neighbourhood, not a doorway. A
#: geocoder returns one point for it, and a tight fence around that point
#: would miss somebody who was plainly there. Still inside the table's 2 km
#: ceiling.
LOCALITY_RADIUS_M = 800

#: The most fences one phone may be given.
#:
#: Android's own ceiling is 100 per app and crossing it does not degrade — the
#: registration call fails, and a feature that silently stopped working for
#: somebody with a hundred and one tasks would be impossible to diagnose from
#: a bug report. Well below the ceiling, because the budget is shared with
#: anything else the app might register later.
FENCE_LIMIT = 80


@dataclass(frozen=True)
class Candidate:
    """One answer a geocoder gave for a name.

    `label` is what the person reads on the confirmation card, so it is the
    geocoder's full description — "Manikonda, Rangareddy, Telangana" — and
    not the word they said. Two candidates that both say "Manikonda" are a
    card with two identical buttons.
    """

    label: str
    latitude: float
    longitude: float
    #: Roughly how specific the answer is: a locality, a city, a country.
    #: Carried through so the caller can refuse a hit so broad it is useless —
    #: a fence around "India" is not a fence.
    kind: str = "unknown"

    def __post_init__(self) -> None:
        if not -90 <= self.latitude <= 90 or not -180 <= self.longitude <= 180:
            raise ValueError("a candidate outside the world is not a candidate")


#: Geocoder result types too broad to put a fence around.
#:
#: A fence needs somewhere a person can be said to arrive at. "Telangana" is
#: not that, and a 800 m circle at the centroid of a state is worse than
#: nothing — it would never fire, and nobody would be able to see why.
#: `county` is deliberately absent, and that cost a correct answer.
#:
#: OpenStreetMap encodes a Telangana *mandal* as `county`, and a mandal is
#: how half the localities around Hyderabad are mapped — "Ameenpur mandal,
#: Sangareddy" is the only entry for Ameenpur there is. Refusing it meant
#: the one right answer for "Aminpur" was filtered out before anybody saw
#: it, leaving a lake and a village 137 km away.
#:
#: A mandal is a sub-district, which is larger than a suburb and still
#: somewhere a person arrives at. A state is not, and that is the line.
TOO_BROAD = frozenset({"country", "state", "region", "province", "continent", "administrative"})


def usable(candidate: Candidate) -> bool:
    """Whether a fence around this would mean anything."""
    return candidate.kind.strip().lower() not in TOO_BROAD


#: How place-like a result is, best first.
#:
#: Nominatim ranks by its own relevance and has no idea that somebody saying
#: "Hitec City" means the district rather than a restaurant called Hi-Tech
#: Bawarchi — which is exactly what it answered, and what got saved. Ordering
#: by what kind of thing a result *is* puts the locality back on top.
#:
#: Anything unlisted sorts after all of these, which is the right place for
#: shops, restaurants and railway platforms: they are real answers and
#: somebody might mean one, so they are offered rather than refused.
LOCALITY_KINDS = (
    "suburb",
    "neighbourhood",
    "quarter",
    "village",
    "town",
    "city_district",
    "district",
    "county",
    "municipality",
    "city",
    "hamlet",
    "locality",
)


def km_between(one: tuple[float, float], two: tuple[float, float]) -> float:
    """Kilometres between two points, on a sphere.

    The ordinary haversine. Accurate to a fraction of a percent, which is
    far beyond what this is for: the question it answers is "is this answer
    down the road or in another district", and the difference between 190
    and 191 kilometres does not change anybody's mind.
    """
    radius = 6371.0
    lat1, lon1 = (math.radians(value) for value in one)
    lat2, lon2 = (math.radians(value) for value in two)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    inner = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(inner)))


def how_place_like(candidate: Candidate) -> int:
    """Lower sorts first. Localities before everything else."""
    kind = candidate.kind.strip().lower()
    try:
        return LOCALITY_KINDS.index(kind)
    except ValueError:
        return len(LOCALITY_KINDS)


#: Romanisations of the same Indian place name.
#:
#: "Aminpur" and "Ameenpur" are one place and OpenStreetMap knows only the
#: second. A search for the first, restricted to the area the speaker is
#: standing in, returns nothing at all — so the only answers left are the
#: exact-spelling ones hundreds of kilometres away, which is how a reminder
#: for a suburb of Hyderabad came to point at a village in Narayanpet.
#:
#: Deliberately tiny. These two vowel pairs are the common ones in Telugu and
#: Hindi romanisation — "een"/"in", "oor"/"ur" — and each variant costs
#: another request to a volunteer-run service. A general transliteration
#: engine is the wrong tool: it would produce dozens of spellings, most of
#: them nothing, and the ones that matter here are few and predictable.
_VARIANTS = (("ee", "i"), ("oo", "u"), ("au", "ou"))

#: How many spellings to try beyond the one that was said.
#:
#: Two, and the cap is the point. The rule below fires on any name
#: containing an `i` or a `u`, which is most of them — "Gachibowli" yields
#: "gacheebowlee", which is nothing. Uncapped, a name with several vowels
#: would mean several requests to a volunteer-run service for answers that do
#: not exist.
#:
#: The waste is bounded in a second way too: variants are only tried when the
#: local search found nothing at all, which for a name that is spelled the way
#: the map spells it never happens.
MAX_VARIANTS = 2


def romanisations(name: str) -> tuple[str, ...]:
    """The name, and the few other ways it is commonly spelled.

    The original always comes first and is never dropped. Duplicates are
    removed, and the rest are capped — see `MAX_VARIANTS`.
    """
    said = (name or "").strip()
    if not said:
        return ()
    found = [said]
    lowered = said.casefold()
    for long, short in _VARIANTS:
        for before, after in ((short, long), (long, short)):
            if before in lowered and len(found) <= MAX_VARIANTS:
                swapped = lowered.replace(before, after)
                if swapped not in {one.casefold() for one in found}:
                    found.append(swapped)
    return tuple(found)


def said_key(text: str | None) -> str:
    """The words, normalised enough to match the same place said twice.

    This is the key that decides whether somebody is asked again, so it has
    to survive the ordinary variation in how a name arrives: case, spacing,
    a trailing full stop, and the accents a transliteration adds. It must not
    go further than that — "Manikonda" and "Manikonda Road" are different
    places, and stemming them together would silently attach a task to the
    wrong fence.

    Returns "" for anything with no letters, which the caller treats as "not
    a place name".
    """
    if not text:
        return ""
    # Decomposed, then recombined without the marks: "Manikoṇḍa" and
    # "Manikonda" are the same word typed by two different keyboards.
    folded = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in folded if not unicodedata.combining(ch))
    cleaned = re.sub(r"[^\w\s]", " ", stripped, flags=re.UNICODE)
    key = " ".join(cleaned.split()).casefold()
    return key if any(ch.isalpha() for ch in key) else ""


def should_promote(mention_count: int) -> bool:
    """Whether this use makes a mentioned place a saved one.

    Called with the count *before* this use, so the second mention promotes.
    """
    return mention_count + 1 >= PROMOTE_AT


def describe(label: str, *, crossing: str = "arrive") -> str:
    """How a place trigger is described to a person.

    The wording is the accuracy promise. "When you are near Manikonda" is a
    sentence a fence that fires a minute late still honours; "as you arrive at
    Manikonda" is not.
    """
    if crossing == "leave":
        return f"when you leave {label}"
    return f"{NEAR_WORDING} {label}"

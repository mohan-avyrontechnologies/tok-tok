"""Resolving a place somebody said into a place a fence can watch.

The two halves of the feature, and the order matters.

**Has this person already answered?** If a previous task said "Manikonda" and
they picked which one, that is the answer for ever and nothing is asked. This
is what makes a single confirmation acceptable — without it, "ask once" would
be "ask every time, politely".

**Otherwise, what could it be?** The geocoder is consulted through a shared
cache and returns candidates, not an answer. For Indian locality names it
offers several plausible ones almost every time, so the product asks rather
than guessing well — a wrong coordinate is a reminder that fires in the wrong
place, which is indistinguishable from a broken feature.

Nothing here writes a place. Resolution is a question; `confirm` is the answer,
and it only ever runs because a person tapped something.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.core import named_places as naming
from toktok.core.errors import ProviderError
from toktok.core.ids import new_id
from toktok.db.models import GeocodeResult, Place
from toktok.logging import get_logger
from toktok.providers.interfaces import GeocodingProvider

log = get_logger(__name__)

#: How long a cached geocode is trusted.
#:
#: Thirty days. Localities do not move, so this is not about staleness — it is
#: about never holding a wrong answer for ever. A geocoder that improves its
#: data, or a first answer that was poor, should eventually be asked again.
CACHE_DAYS = 30


@dataclass(frozen=True)
class Resolution:
    """What is known about a place somebody named.

    Exactly one of these three is meaningful, and the caller reads them in
    this order:

    `place` — already answered. Use it, ask nothing.
    `candidates` — a choice to put in front of somebody.
    `failed` — the geocoder could not be reached. Different from an empty
    candidate list, which means "there is no such place", and the difference
    matters because one is worth retrying and the other is not.
    """

    said: str
    place: Place | None = None
    candidates: tuple[naming.Candidate, ...] = ()
    failed: str | None = None

    @property
    def needs_asking(self) -> bool:
        return self.place is None and bool(self.candidates)


class PlaceNaming:
    def __init__(self, db: AsyncSession, geocoder: GeocodingProvider) -> None:
        self.db = db
        self.geocoder = geocoder

    async def resolve(
        self, *, user_id: str, said: str, near: tuple[float, float] | None = None
    ) -> Resolution:
        """What this person means by this name."""
        key = naming.said_key(said)
        if not key:
            return Resolution(said=said)

        remembered = await self.remembered(user_id=user_id, said=said)
        if remembered is not None:
            return Resolution(said=said, place=remembered)

        try:
            candidates = await self._candidates(said=said, near=near)
        except ProviderError as exc:
            # Said rather than swallowed. A card that offers nothing because
            # the geocoder is down should say so — the person can still pick
            # a place by hand, and "no such place" would be a lie.
            log.info("places.geocode_failed", reason=str(exc))
            return Resolution(said=said, failed=str(exc))

        usable = tuple(one for one in candidates if naming.usable(one))
        if len(usable) != len(candidates):
            # Logged rather than silent: a geocoder that only ever answers
            # with states is a geocoder that is not working, and the symptom
            # would otherwise be an empty card.
            log.info(
                "places.candidates_too_broad",
                offered=len(candidates),
                kept=len(usable),
            )
        return Resolution(said=said, candidates=usable)

    async def remembered(self, *, user_id: str, said: str) -> Place | None:
        """The place this person already chose for this name, if any.

        Matched on the normalised words rather than the raw ones, so "at
        Manikonda." and "Manikonda" are the same question. `said_key` is
        deliberately conservative about what counts as the same name — see
        its docstring.
        """
        key = naming.said_key(said)
        if not key:
            return None
        found: Place | None = await self.db.scalar(
            select(Place).where(Place.user_id == user_id, Place.said_as == key)
        )
        return found

    async def confirm(
        self,
        *,
        user_id: str,
        said: str,
        label: str,
        latitude: float,
        longitude: float,
        radius_m: int | None = None,
    ) -> Place:
        """Record the answer a person gave, and remember it for ever.

        Idempotent on the name: confirming the same words twice counts as a
        second *mention* rather than creating a second place, which is also
        how a mentioned place earns promotion.
        """
        key = naming.said_key(said)
        existing = await self.remembered(user_id=user_id, said=said)
        if existing is not None:
            return await self.mention(existing)

        place = Place(
            id=new_id(),
            user_id=user_id,
            # The geocoder's label, not the word said: "Manikonda,
            # Rangareddy" is what distinguishes this from the other
            # Manikonda, and the person chose it on that basis.
            label=label.strip()[:64] or said.strip()[:64],
            kind=naming.MENTIONED,
            latitude=latitude,
            longitude=longitude,
            radius_m=radius_m or naming.LOCALITY_RADIUS_M,
            said_as=key or None,
            mention_count=1,
        )
        self.db.add(place)
        await self.db.flush()
        log.info(
            "places.mentioned_confirmed",
            place_id=place.id,
            radius_m=place.radius_m,
        )
        return place

    async def mention(self, place: Place) -> Place:
        """Count another task naming this place, promoting it if it is time.

        The promotion is the agreed rule: a place named by two separate tasks
        is somewhere this person actually goes, so it stops being a detail of
        one task and becomes one of their places. One mention is a
        coincidence and stays invisible.
        """
        before = place.mention_count
        place.mention_count = before + 1
        if place.kind == naming.MENTIONED and naming.should_promote(before):
            place.kind = naming.SAVED
            log.info("places.promoted", place_id=place.id, mentions=place.mention_count)
        await self.db.flush()
        return place

    # -- the cache ---------------------------------------------------------

    @property
    def _made_by(self) -> str:
        """Who produced a cached answer, and by what method.

        The provider alone is not enough. A geocode is kept for thirty days,
        so changing *how* the search works would otherwise change nothing
        anybody already has: the fix ships and every name looked up before it
        keeps returning the old result for a month.

        That is not hypothetical. "aminpur" near Hyderabad was cached by the
        single-pass search that answered with a village 137 km away, and the
        two-pass replacement would not have been consulted until late
        November. Bumping the strategy retires those entries the moment the
        new code runs.
        """
        return f"{self.geocoder.name}/{self.geocoder.strategy}"

    async def _candidates(
        self, *, said: str, near: tuple[float, float] | None
    ) -> list[naming.Candidate]:
        key = _cache_key(said=said, near=near)
        cached = await self.db.scalar(select(GeocodeResult).where(GeocodeResult.query_key == key))
        if cached is not None and cached.driver == self._made_by and not _stale(cached):
            return [
                naming.Candidate(
                    label=str(row.get("label") or ""),
                    latitude=float(row.get("latitude") or 0.0),
                    longitude=float(row.get("longitude") or 0.0),
                    kind=str(row.get("kind") or "unknown"),
                )
                for row in cached.candidates
                if isinstance(row, dict)
            ]

        found = await self.geocoder.geocode(said, near=near)
        payload = [
            {
                "label": one.label,
                "latitude": one.latitude,
                "longitude": one.longitude,
                "kind": one.kind,
            }
            for one in found
        ]
        if cached is None:
            self.db.add(
                GeocodeResult(
                    id=new_id(),
                    query_key=key,
                    candidates=payload,
                    driver=self._made_by,
                )
            )
        else:
            cached.candidates = payload
            cached.driver = self._made_by
            cached.created_at = dt.datetime.now(dt.UTC)
        await self.db.flush()
        return found


def _cache_key(*, said: str, near: tuple[float, float] | None) -> str:
    """One key per question, where the bias is part of the question.

    "Manikonda" near Hyderabad and "Manikonda" near Delhi have different best
    answers, so caching them together would serve one person the other's
    first choice. Rounded to whole degrees — about 110 km — because that is
    the resolution at which the bias actually changes the result, and a key
    per GPS fix would be a cache that never hit.
    """
    key = naming.said_key(said) or said.strip().casefold()
    if near is None:
        return key[:200]
    latitude, longitude = near
    return f"{key}@{round(latitude)},{round(longitude)}"[:200]


def _stale(cached: GeocodeResult) -> bool:
    age = dt.datetime.now(dt.UTC) - cached.created_at
    return age > dt.timedelta(days=CACHE_DAYS)

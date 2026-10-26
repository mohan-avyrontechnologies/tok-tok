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
from toktok.core import places_said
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

    async def settle(self, *, user_id: str, said: str) -> Place | None:
        """Pick a place for these words without asking anybody.

        The confirmation card is gone — nothing is proposed any more — so a
        task that names "Aminpur" has to arrive with somewhere to fire, and
        this is what decides where. Three answers, in order of how much they
        rest on a guess:

        **The one they already chose.** Same words, same person, answered
        once before. Nothing here is a guess.

        **A place of their own.** "home" and "the office" are not geocoding
        questions — sent to a geocoder they come back with a town in
        Michigan — and this person's saved places are the right answer. The
        same rule the client applies in `named-place-match.ts`.

        **The best local candidate**, which is the only real guess, and the
        reason every auto-created row says "Added: …" and carries a Change
        place action. Ordered the way `_best` describes: something that is a
        locality beats something that is a shop, and nearer beats further.

        Returns None when there is nothing to pick from. The task is still
        created — it simply names a place nobody has matched yet, which the
        row says and offers to fix.

        The chosen place is recorded as a mentioned place, exactly as a
        tapped candidate would be, so the *next* task naming it takes the
        first branch and no second guess is made.
        """
        key = naming.said_key(said)
        if not key:
            return None

        remembered = await self.remembered(user_id=user_id, said=said)
        if remembered is not None:
            return remembered

        wanted = places_said.points_at_a_saved_place(said)
        if wanted is not None:
            own: Place | None = await self.db.scalar(
                select(Place).where(Place.user_id == user_id, Place.kind == wanted).limit(1)
            )
            # None is a real answer here and not a reason to geocode: they
            # said "home" and have not saved one, so there is nothing to
            # pick and asking a geocoder would invent something.
            return own

        near = await self.bias_for(user_id=user_id)
        try:
            candidates = await self._candidates(said=said, near=near)
        except ProviderError as exc:
            # The task still gets made. A geocoder being down is not a
            # reason to lose what somebody said.
            log.info("places.autopick_unavailable", reason=str(exc))
            return None

        best = _best(tuple(one for one in candidates if naming.usable(one)), near=near)
        if best is None:
            log.info("places.autopick_found_nothing", said=said[:60])
            return None

        log.info(
            "places.autopicked",
            said=said[:60],
            label=best.label[:60],
            kind=best.kind,
            km=round(naming.km_between(near, (best.latitude, best.longitude)), 1) if near else None,
        )
        return await self.confirm(
            user_id=user_id,
            said=said,
            label=best.label,
            latitude=best.latitude,
            longitude=best.longitude,
        )

    async def bias_for(self, *, user_id: str) -> tuple[float, float] | None:
        """Roughly where this person's places are, for biasing a search.

        The phone's own position would be better and is not available: this
        runs in a worker reading a recording, with no device attached to ask.
        What the server does know is where this person has saved places, and
        somebody's home is a far better guess at which Aminpur they mean
        than no guess at all.

        Home first, because it is the one place almost everybody sets and the
        one most likely to be in the city they live in. Any saved place
        otherwise — including a mentioned one, since a locality they
        confirmed last week is evidence about where they are too.
        """
        found = await self.db.scalars(
            select(Place)
            .where(Place.user_id == user_id)
            # `home` sorts before `custom`, `mentioned` and `office`
            # alphabetically, which is luck rather than design — so it is
            # ordered explicitly.
            .order_by((Place.kind != naming.HOME).asc(), Place.created_at.asc())
            .limit(1)
        )
        place = found.first()
        return (place.latitude, place.longitude) if place else None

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


def _best(
    candidates: tuple[naming.Candidate, ...], *, near: tuple[float, float] | None
) -> naming.Candidate | None:
    """The one to pick when nobody is being asked.

    Two rules, in this order, and the order is the lesson from what the
    geocoder actually returns.

    **A locality beats a business.** Asked for "hi tech city" near Hyderabad,
    Nominatim's own best answer was a restaurant called Hi-Tech Bawarchi and
    the district came third. Somebody naming a place in a sentence about
    meeting a person means the area, not a shop that shares its name.

    **Then nearer beats further.** Among things that are equally place-like,
    the one closest to where this person's places are is the one they meant.

    Without a bias there is no distance to compare, so the ordering falls
    back to how place-like each answer is and then to the order the geocoder
    gave — which already puts its own best guess first.
    """
    if not candidates:
        return None
    if near is None:
        return sorted(candidates, key=naming.how_place_like)[0]
    return sorted(
        candidates,
        key=lambda one: (
            naming.how_place_like(one),
            naming.km_between(near, (one.latitude, one.longitude)),
        ),
    )[0]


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

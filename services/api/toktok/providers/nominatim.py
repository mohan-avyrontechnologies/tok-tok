"""Geocoding through OpenStreetMap's Nominatim.

Chosen for the same reason Overpass was chosen for nearby places: it is the
open-data answer, it costs nothing, and the product's first audience is in
India where the commercial geocoders are the expensive ones.

## What using it responsibly requires

Nominatim's usage policy is not a rate limit in the ordinary sense — it is a
request to behave, and a service that ignores it gets blocked by IP with no
warning. Three obligations, all of them met here rather than hoped for:

**An identifying User-Agent.** A generic one is explicitly grounds for
blocking. `TOKTOK_GEOCODING_AGENT` carries a contact address so that if this
ever misbehaves somebody can be told rather than having to guess.

**At most one request per second.** Serialised through a lock in this process
rather than left to chance. One process, one lock — which is honest about its
limit: several API instances would each hold their own, and the cache below is
what actually keeps the volume down.

**No bulk use.** The cache is the whole of this. A locality name resolves to
the same coordinates for everybody who ever says it, so the second person to
mention Manikonda costs a database read. Without that, a shared geocoder
would be hit once per task per person, which is precisely the bulk use the
policy refuses.

## Why the cache is not optional

It is also the only thing that makes this fast enough to put a person in
front of. A geocode is a round trip to a volunteer-run service across the
world; a cached one is a primary-key lookup. The confirmation card appears
while somebody is still reading the task, or it is not a confirmation, it is
a wait.
"""

from __future__ import annotations

import asyncio

import httpx

from toktok.config import Settings
from toktok.core import named_places as naming
from toktok.core.errors import ProviderError
from toktok.core.named_places import Candidate
from toktok.logging import get_logger

log = get_logger(__name__)

ENDPOINT = "https://nominatim.openstreetmap.org/search"

#: The policy's minimum gap between requests, in seconds.
MIN_INTERVAL = 1.0

#: How long to wait for an answer.
#:
#: Short, because a person is looking at a loading state. A geocode that takes
#: eight seconds has already failed as far as the confirmation card is
#: concerned, and the card's fallback — let them pick the place by hand — is
#: better than a spinner.
TIMEOUT = 6.0

#: How many answers to offer.
#:
#: Five, which is more than the two or three a person will read and enough
#: that the right Manikonda is among them. The caller filters the useless ones
#: out, so asking for a few spare is cheaper than asking twice.
LIMIT = 5


class NominatimGeocoder:
    """Names to coordinates, politely."""

    name = "nominatim"

    #: Bumped when the questions asked of Nominatim change.
    #:
    #: `near-first` is the two-pass search: once restricted to the area the
    #: person is in, then once unrestricted. `1` was the single pass that
    #: handed the viewbox over as a preference and had it ignored.
    #:
    #: Cached answers carry this, so changing it retires every entry made by
    #: the old method rather than serving them for the rest of their thirty
    #: days. See `GeocodingProvider.strategy`.
    strategy = "near-first"

    def __init__(self, settings: Settings) -> None:
        self._agent = settings.geocoding_agent
        # One lock per instance, and the provider is memoised by the registry,
        # so this is one lock per process. See the module docstring for what
        # that does and does not guarantee.
        self._gate = asyncio.Lock()
        self._last = 0.0

    async def geocode(
        self,
        query: str,
        *,
        near: tuple[float, float] | None = None,
        country: str | None = "in",
        limit: int = LIMIT,
    ) -> list[Candidate]:
        """Candidates for a name: near ones first, then anywhere.

        `near` used to be a preference passed to Nominatim as a viewbox, and
        a preference is a thing Nominatim is free to ignore. It did. Asked
        for "hi tech city" with Hyderabad as a preference it answered with a
        mobile-repair shop in Pune, then a restaurant, and the actual
        district third — and the restaurant is what got saved. Asked for
        "aminpur" the same way, every answer was hundreds of kilometres
        away, and one of those got saved too.

        So there are two searches. One restricted to the area, whose answers
        go first, and one unrestricted, whose answers follow — because a
        person who means the Manikonda four hundred kilometres away can
        still mean it, and a hard restriction would turn a confirmation into
        a wrong answer with no way to correct it. They just no longer have
        to scroll past it to reach the one down the road.

        Two requests where there was one, three when a spelling variant is
        tried. All of it cached afterwards, which is what keeps this inside
        Nominatim's usage policy — see the module docstring.

        Returns an empty list when the geocoder has nothing, which is a real
        answer and not an error — plenty of what people say is not a place.
        Raises only when the service itself failed, so the caller can tell
        "no such place" from "ask again later".
        """
        said = (query or "").strip()
        if not said:
            return []

        if near is None:
            return _ordered(await self._ask(said, near=None, bounded=False, country=country))

        # Near first, and *restricted* to near.
        #
        # The viewbox on its own is a preference that Nominatim is free to
        # ignore, and it does: "hi tech city" with Hyderabad as a preference
        # answered with a mobile-repair shop in Pune, a restaurant, and then
        # the actual district. Asked the same question restricted to the
        # area, it answers with the district.
        #
        # So the local answers are collected separately and put first, and
        # the unrestricted search still runs so somewhere genuinely distant
        # is still offered. A person who means the Manikonda four hundred
        # kilometres away can still pick it; they just no longer have to
        # scroll past it to reach the one down the road.
        local = await self._ask(said, near=near, bounded=True, country=country)
        if not local:
            # Nothing local under that spelling. "Aminpur" finds nothing
            # around Hyderabad because OpenStreetMap calls it "Ameenpur" —
            # one vowel, and without this the only answers left are the
            # exact-spelling ones in other districts.
            for variant in naming.romanisations(said)[1:]:
                local = await self._ask(variant, near=near, bounded=True, country=country)
                if local:
                    log.info("places.found_under_another_spelling", said=said, as_=variant)
                    break

        wide = await self._ask(said, near=near, bounded=False, country=country)
        return (
            _ordered(local)[:limit]
            + [one for one in _ordered(wide) if not _already(one, local)][:limit]
        )

    async def _ask(
        self,
        said: str,
        *,
        near: tuple[float, float] | None,
        bounded: bool,
        country: str | None,
    ) -> list[Candidate]:
        """One search. Raises only when the service itself failed."""
        params: dict[str, str | int] = {
            "q": said,
            "format": "jsonv2",
            "limit": LIMIT,
            "addressdetails": 0,
        }
        if country:
            params["countrycodes"] = country
        if near is not None:
            latitude, longitude = near
            # A box roughly 200 km on a side.
            params["viewbox"] = (
                f"{longitude - 1:.4f},{latitude + 1:.4f},{longitude + 1:.4f},{latitude - 1:.4f}"
            )
            if bounded:
                params["bounded"] = 1

        async with self._gate:
            await self._wait_our_turn()
            try:
                async with httpx.AsyncClient(timeout=TIMEOUT) as http:
                    response = await http.get(
                        ENDPOINT,
                        params=params,
                        headers={"User-Agent": self._agent, "Accept-Language": "en"},
                    )
            except Exception as exc:
                raise ProviderError(
                    f"the geocoder could not be reached ({type(exc).__name__})"
                ) from exc
            finally:
                self._last = asyncio.get_running_loop().time()

        if response.status_code == 429 or response.status_code == 403:
            # The two the policy produces. Said plainly, because the fix is
            # operational rather than something a retry will help with.
            raise ProviderError("the geocoder is refusing requests from this server")
        if response.status_code >= 400:
            raise ProviderError(f"the geocoder answered {response.status_code}")

        try:
            found = response.json()
        except Exception:
            raise ProviderError("the geocoder returned something that was not JSON") from None

        return _as_candidates(found)

    async def _wait_our_turn(self) -> None:
        """Hold the floor for at least a second between requests."""
        now = asyncio.get_running_loop().time()
        gap = now - self._last
        if self._last and gap < MIN_INTERVAL:
            await asyncio.sleep(MIN_INTERVAL - gap)


def _ordered(candidates: list[Candidate]) -> list[Candidate]:
    """Localities before shops, in the order the geocoder gave otherwise.

    Nominatim ranks by its own relevance and has no idea that somebody
    saying "Hitec City" means the district rather than a restaurant called
    Hi-Tech Bawarchi — which is what it answered, and what got saved. A
    stable sort, so within a kind the geocoder's own judgement is kept.
    """
    return sorted(candidates, key=naming.how_place_like)


def _already(candidate: Candidate, seen: list[Candidate]) -> bool:
    """Whether this is one of those, give or take a few metres.

    Compared on coordinates rather than labels: the same place comes back
    from two searches with the same point and occasionally a differently
    truncated description. Four decimal places is about eleven metres.
    """
    return any(
        round(candidate.latitude, 4) == round(one.latitude, 4)
        and round(candidate.longitude, 4) == round(one.longitude, 4)
        for one in seen
    )


def _as_candidates(found: object) -> list[Candidate]:
    """Nominatim's answers, as this product's own type.

    Tolerant: a result missing a field is skipped rather than fatal. The
    service is volunteer-run and its response shape has changed before, and
    one odd row must not cost a person the four good ones beside it.
    """
    if not isinstance(found, list):
        return []
    candidates: list[Candidate] = []
    for row in found:
        if not isinstance(row, dict):
            continue
        try:
            latitude = float(row["lat"])
            longitude = float(row["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        label = str(row.get("display_name") or row.get("name") or "").strip()
        if not label:
            continue
        try:
            candidates.append(
                Candidate(
                    # Trimmed: a full `display_name` runs to the country and
                    # the postcode, and the card has one line.
                    label=_short_label(label),
                    latitude=latitude,
                    longitude=longitude,
                    # `addresstype` on jsonv2 — "suburb", "village", "city".
                    # The caller refuses the ones too broad to arrive at.
                    kind=str(row.get("addresstype") or row.get("type") or "unknown"),
                )
            )
        except ValueError:
            # A coordinate outside the world. `Candidate` refuses it at
            # construction, which is where that belongs.
            continue
    return candidates


#: How many comma-separated parts of a `display_name` to keep.
#:
#: Three: the place, and enough around it to tell two answers apart —
#: "Manikonda, Rangareddy, Telangana" against "Manikonda, Mahbubnagar,
#: Telangana". The country and postcode are the same on every row and so tell
#: a reader nothing.
LABEL_PARTS = 3


def _short_label(display_name: str) -> str:
    parts = [part.strip() for part in display_name.split(",") if part.strip()]
    return ", ".join(parts[:LABEL_PARTS])

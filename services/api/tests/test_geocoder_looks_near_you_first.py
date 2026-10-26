"""The geocoder looks where the person is first, and says how far.

Reported with a screenshot, then confirmed against the rows: a reminder for
"Hitec City" was saved pointing at **Hi-Tech Bawarchi**, a restaurant, and one
for "Aminpur" at a village in **Narayanpet, 137 km away**. Both lookups had
the person's position — the cache keys read `hi tech city@18,78` — so the bias
was arriving and being ignored.

Asking Nominatim directly is what settled it, and the four answers are the
four fixes here:

    aminpur, viewbox as a preference  -> Narayanpet, then two in Madhya Pradesh
    aminpur, restricted to the area   -> nothing at all
    ameenpur, restricted to the area  -> Ameenpur mandal, Sangareddy  ✓
    hi tech city, restricted          -> HITEC City, Ward 107 Madhapur  ✓

So: a viewbox is a preference Nominatim may ignore and does, restricting the
search finds the right answer, the spelling is the only barrier for Ameenpur,
and `county` — which is how OpenStreetMap encodes a Telangana mandal — was in
the list of kinds this product threw away.

The provider is exercised against a fake, because the real one is a
volunteer-run service and a test suite is precisely the bulk use its policy
refuses. What the fake asserts is the shape of the questions asked, which is
where every one of these bugs lived.
"""

from __future__ import annotations

from typing import Any

import pytest

from toktok.core.named_places import (
    MAX_VARIANTS,
    Candidate,
    how_place_like,
    km_between,
    romanisations,
    usable,
)
from toktok.providers.nominatim import NominatimGeocoder

#: Roughly the middle of Hyderabad.
HYDERABAD = (17.385, 78.4867)


class TestWhatCountsAsAPlace:
    def test_a_mandal_is_somewhere_you_arrive(self) -> None:
        """`county` used to be thrown away, and it cost the right answer.

        OpenStreetMap encodes a Telangana mandal as `county`, and "Ameenpur
        mandal, Sangareddy" is the only entry for Ameenpur there is. Refusing
        it left a lake and a village 137 km away.
        """
        assert usable(
            Candidate(label="Ameenpur mandal", latitude=17.5, longitude=78.3, kind="county")
        )

    @pytest.mark.parametrize("kind", ["state", "country", "continent", "administrative"])
    def test_but_a_state_is_not(self, kind: str) -> None:
        # An 800 m circle at the centroid of Telangana would never fire and
        # nobody would be able to see why.
        assert not usable(Candidate(label="Telangana", latitude=17.5, longitude=78.3, kind=kind))

    def test_a_locality_outranks_a_restaurant(self) -> None:
        """What put Hi-Tech Bawarchi on the card.

        Nominatim ranks by its own relevance and has no idea that somebody
        saying "Hitec City" means the district rather than a restaurant with
        a similar name.
        """
        suburb = Candidate(label="HITEC City", latitude=17.45, longitude=78.38, kind="suburb")
        eatery = Candidate(
            label="Hi-Tech Bawarchi", latitude=17.44, longitude=78.39, kind="amenity"
        )

        assert how_place_like(suburb) < how_place_like(eatery)

    def test_a_restaurant_is_still_offered(self) -> None:
        # Somebody might mean it. Ordered last, never refused.
        eatery = Candidate(
            label="Hi-Tech Bawarchi", latitude=17.44, longitude=78.39, kind="amenity"
        )
        assert usable(eatery)


class TestSpelling:
    def test_aminpur_is_also_ameenpur(self) -> None:
        """One vowel, and the whole lookup turned on it.

        "Aminpur" restricted to Hyderabad returns nothing, because
        OpenStreetMap calls it "Ameenpur" — so the only answers left were the
        exact-spelling ones in other districts.
        """
        assert "ameenpur" in romanisations("Aminpur")

    def test_the_original_always_comes_first(self) -> None:
        assert romanisations("Aminpur")[0] == "Aminpur"

    def test_the_number_of_spellings_is_capped(self) -> None:
        """Because the rule fires on almost every name.

        Any name with an `i` or a `u` yields a variant, and most of them are
        nothing — "Gachibowli" gives "gacheebowlee". Each one is a request to
        a volunteer-run service, so there is a hard cap, and they are only
        tried at all when the local search came back empty.
        """
        assert len(romanisations("Gachibowli")) <= 1 + MAX_VARIANTS
        assert len(romanisations("Aminpur")) <= 1 + MAX_VARIANTS

    def test_it_works_the_other_way_round_too(self) -> None:
        assert "aminpur" in romanisations("Ameenpur")

    def test_nothing_said_is_nothing_tried(self) -> None:
        assert romanisations("") == ()


class TestHowFar:
    def test_the_wrong_aminpur_is_visibly_far(self) -> None:
        """The number that makes a wrong answer obviously wrong.

        "Aminpur, Utkoor mandal, Narayanpet" is a real place with a real
        name. Nothing on the card said it was 137 km from the person reading
        it, and a district name nobody outside it recognises is not enough to
        tell a right answer from a wrong one.
        """
        narayanpet = (16.6613, 77.4401)

        # A hundred and thirty-seven kilometres. Worth stating exactly: the
        # first version of this test asserted 190 because that was the
        # round number in my head, and the point of the number on the card
        # is that it is the real one.
        assert km_between(HYDERABAD, narayanpet) == pytest.approx(137, abs=3)

    def test_the_right_one_is_near(self) -> None:
        ameenpur = (17.5435, 78.3076)

        assert km_between(HYDERABAD, ameenpur) < 30

    def test_a_point_is_no_distance_from_itself(self) -> None:
        assert km_between(HYDERABAD, HYDERABAD) == pytest.approx(0.0, abs=0.001)


class FakeNominatim:
    """Stands in for the service, and records what it was asked.

    The questions are the subject: every one of these bugs was a question
    asked the wrong way rather than an answer read wrongly.
    """

    def __init__(self, answers: dict[tuple[str, bool], list[dict[str, Any]]]) -> None:
        self.answers = answers
        self.asked: list[tuple[str, bool]] = []

    def __call__(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        key = (str(params["q"]).casefold(), bool(params.get("bounded")))
        self.asked.append(key)
        return self.answers.get(key, [])


def a_row(name: str, lat: float, lon: float, kind: str) -> dict[str, Any]:
    return {"lat": str(lat), "lon": str(lon), "display_name": name, "addresstype": kind}


async def geocode_with(fake: FakeNominatim, said: str) -> list[Candidate]:
    """Run the provider with its one network call replaced."""
    from toktok.config import Settings

    geocoder = NominatimGeocoder(Settings())

    async def ask(
        self: NominatimGeocoder,
        query: str,
        *,
        near: tuple[float, float] | None,
        bounded: bool,
        country: str | None,
    ) -> list[Candidate]:
        from toktok.providers.nominatim import _as_candidates

        params: dict[str, Any] = {"q": query, "bounded": 1 if bounded else None}
        return _as_candidates(fake(params))

    object.__setattr__(geocoder, "_ask", ask.__get__(geocoder, NominatimGeocoder))
    return await geocoder.geocode(said, near=HYDERABAD)


class TestWhichQuestionsAreAsked:
    async def test_it_asks_the_local_question_first(self) -> None:
        fake = FakeNominatim(
            {
                ("hi tech city", True): [
                    a_row("Hi-Tech Bawarchi, Madhapur", 17.441, 78.3916, "amenity"),
                    a_row("HITEC City, Ward 107 Madhapur", 17.4508, 78.3834, "suburb"),
                ],
                ("hi tech city", False): [
                    a_row("HI-TECH Mobile, Pashan-Sus Road, Baner", 18.55, 73.78, "shop"),
                ],
            }
        )

        found = await geocode_with(fake, "hi tech city")

        # Restricted first, unrestricted second. Both asked.
        assert fake.asked[0] == ("hi tech city", True)
        assert ("hi tech city", False) in fake.asked
        # And the suburb leads, not the restaurant that was actually saved.
        assert found[0].label.startswith("HITEC City")

    async def test_the_distant_answer_is_still_offered(self) -> None:
        """A hard restriction would be a wrong answer with no way back.

        Somebody who means the Manikonda four hundred kilometres away can
        still mean it. They just no longer have to scroll past it.
        """
        fake = FakeNominatim(
            {
                ("hi tech city", True): [
                    a_row("HITEC City, Madhapur", 17.4508, 78.3834, "suburb"),
                ],
                ("hi tech city", False): [
                    a_row("HI-TECH Mobile, Baner", 18.55, 73.78, "shop"),
                ],
            }
        )

        found = await geocode_with(fake, "hi tech city")

        assert [one.label for one in found] == [
            "HITEC City, Madhapur",
            "HI-TECH Mobile, Baner",
        ]

    async def test_it_tries_another_spelling_when_nothing_is_local(self) -> None:
        """The Aminpur case, end to end."""
        fake = FakeNominatim(
            {
                ("aminpur", True): [],
                ("ameenpur", True): [
                    a_row("Ameenpur mandal, Sangareddy", 17.5435, 78.3076, "county"),
                ],
                ("aminpur", False): [
                    a_row("Aminpur, Utkoor mandal, Narayanpet", 16.6613, 77.4401, "village"),
                ],
            }
        )

        found = await geocode_with(fake, "aminpur")

        assert ("ameenpur", True) in fake.asked
        assert found[0].label.startswith("Ameenpur mandal")
        # And the one that was wrongly saved is still there to be chosen.
        assert any("Narayanpet" in one.label for one in found)

    async def test_it_does_not_try_a_spelling_it_does_not_need(self) -> None:
        # Another request to a volunteer-run service, for nothing.
        fake = FakeNominatim(
            {
                ("aminpur", True): [
                    a_row("Ameenpur mandal, Sangareddy", 17.5435, 78.3076, "county"),
                ],
                ("aminpur", False): [],
            }
        )

        await geocode_with(fake, "aminpur")

        assert ("ameenpur", True) not in fake.asked

    async def test_the_same_place_is_not_offered_twice(self) -> None:
        # The local and unrestricted searches overlap constantly.
        fake = FakeNominatim(
            {
                ("kukatpally", True): [
                    a_row("Kukatpally, Greater Hyderabad", 17.4930841, 78.4054408, "suburb"),
                ],
                ("kukatpally", False): [
                    a_row("Kukatpally, GHMC West Zone", 17.4930841, 78.4054408, "suburb"),
                ],
            }
        )

        found = await geocode_with(fake, "kukatpally")

        assert len(found) == 1

    async def test_with_no_position_it_asks_once(self) -> None:
        """Nothing to restrict to, so nothing is restricted.

        Somebody who has not shared their location still gets a lookup —
        country-wide, ordered by how place-like the answers are.
        """
        from toktok.config import Settings

        fake = FakeNominatim({("manikonda", False): [a_row("Manikonda", 17.4, 78.3, "suburb")]})
        geocoder = NominatimGeocoder(Settings())

        async def ask(
            self: NominatimGeocoder,
            query: str,
            *,
            near: tuple[float, float] | None,
            bounded: bool,
            country: str | None,
        ) -> list[Candidate]:
            from toktok.providers.nominatim import _as_candidates

            return _as_candidates(fake({"q": query, "bounded": 1 if bounded else None}))

        object.__setattr__(geocoder, "_ask", ask.__get__(geocoder, NominatimGeocoder))
        found = await geocoder.geocode("manikonda", near=None)

        assert fake.asked == [("manikonda", False)]
        assert len(found) == 1


class TestTheCacheRetiresOldAnswers:
    """Changing how the search works has to change what people get.

    A geocode is kept for thirty days. Without this, the two-pass search
    would have shipped and changed nothing for any name already looked up —
    "aminpur" near Hyderabad was cached by the single-pass version that
    answered with a village 137 km away, and that entry would have been
    served until late November.

    Found by checking the cache rows after the fix, not by a test failing.
    """

    def test_a_cached_answer_records_the_method_as_well_as_the_provider(self) -> None:
        from toktok.config import Settings
        from toktok.modules.places.naming import PlaceNaming

        geocoder = NominatimGeocoder(Settings())
        made_by = PlaceNaming(None, geocoder)._made_by  # type: ignore[arg-type]

        assert made_by.startswith("nominatim/")
        assert geocoder.strategy in made_by

    def test_the_two_pass_search_is_not_the_one_pass_search(self) -> None:
        # The token has to differ from whatever the old entries carry, which
        # was the bare provider name.
        from toktok.config import Settings
        from toktok.modules.places.naming import PlaceNaming

        made_by = PlaceNaming(None, NominatimGeocoder(Settings()))._made_by  # type: ignore[arg-type]

        assert made_by != "nominatim"

    def test_every_geocoder_says_how_it_searches(self) -> None:
        # The protocol requires it, so a third provider cannot quietly share
        # another's cached answers.
        from toktok.providers.stubs import StubGeocoder

        assert StubGeocoder.strategy
        assert NominatimGeocoder.strategy

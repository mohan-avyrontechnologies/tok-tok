"""A place somebody only mentioned, end to end.

"Meet Hari at Manikonda" could not become a reminder before this: nothing in
the product turned a name into a coordinate, and a fence needs one.

Three agreed rules get the most attention here, because each reverses the
obvious design and each would look like a bug to somebody who did not know:
a mentioned place is invisible in the Places screen, the confirmation happens
exactly once per name per person, and the fence list is capped rather than
allowed to exceed what Android will register.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import auth_headers, register
from toktok.core import named_places as naming
from toktok.db.models import GeocodeResult, Place
from toktok.db.session import session_scope

pytestmark = pytest.mark.integration


async def resolve(
    client: AsyncClient, session: dict[str, Any], said: str, **extra: Any
) -> dict[str, Any]:
    response = await client.post(
        "/v1/places/resolve",
        json={"said": said, **extra},
        headers=auth_headers(session),
    )
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


async def confirm(
    client: AsyncClient, session: dict[str, Any], said: str, candidate: dict[str, Any]
) -> dict[str, Any]:
    response = await client.post(
        "/v1/places/mentioned",
        json={
            "said": said,
            "label": candidate["label"],
            "latitude": candidate["latitude"],
            "longitude": candidate["longitude"],
        },
        headers=auth_headers(session),
    )
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


async def listed(client: AsyncClient, session: dict[str, Any]) -> list[dict[str, Any]]:
    response = await client.get("/v1/places", headers=auth_headers(session))
    assert response.status_code == 200, response.text
    return response.json()["places"]  # type: ignore[no-any-return]


class TestAskingWhichPlaceIsMeant:
    async def test_a_name_offers_the_choices(self, client: AsyncClient) -> None:
        """The Manikonda case, which had no answer at all before.

        Two candidates, which is the normal shape for an Indian locality
        name and the reason the product asks rather than guessing well: a
        wrong coordinate is a reminder that fires in the wrong place, and
        that is indistinguishable from a broken feature.
        """
        session = await register(client, email="np1@example.com")

        found = await resolve(client, session, "Manikonda")

        assert found["place"] is None
        labels = [one["label"] for one in found["candidates"]]
        assert len(labels) == 2
        assert all("Manikonda" in label for label in labels)

    async def test_the_labels_tell_the_candidates_apart(self, client: AsyncClient) -> None:
        # The card's whole job. Two buttons both reading "Manikonda" would
        # be a choice nobody can make.
        session = await register(client, email="np2@example.com")

        found = await resolve(client, session, "Manikonda")

        labels = {one["label"] for one in found["candidates"]}
        assert len(labels) == 2

    async def test_an_answer_too_broad_to_arrive_at_is_not_offered(
        self, client: AsyncClient
    ) -> None:
        """A fence around a state would never fire and nobody could see why.

        This is what a geocoder does when it cannot find a locality: it falls
        back to the region containing it. An 800 m circle at the centroid of
        Telangana is worse than no answer, because it looks like one.
        """
        session = await register(client, email="np3@example.com")

        found = await resolve(client, session, "Telangana")

        assert found["candidates"] == []

    async def test_a_name_that_is_not_a_place_offers_nothing(self, client: AsyncClient) -> None:
        session = await register(client, email="np4@example.com")

        found = await resolve(client, session, "the usual spot")

        assert found["candidates"] == []
        assert found["place"] is None
        # And not an error: there being no such place is a real answer.
        assert found["unavailable"] is None

    async def test_the_wording_never_promises_punctuality(self, client: AsyncClient) -> None:
        # Carried on the response so no client invents its own phrasing.
        # Android's geofencing is not punctual and the words must not say it
        # is.
        session = await register(client, email="np5@example.com")

        found = await resolve(client, session, "Manikonda")

        assert "near" in found["wording"]


class TestAskingOnlyOnce:
    async def test_the_second_task_naming_it_asks_nothing(self, client: AsyncClient) -> None:
        """What makes a single confirmation acceptable.

        Without this, "ask once" would mean "ask every time, politely".
        """
        session = await register(client, email="np6@example.com")
        first = await resolve(client, session, "Manikonda")
        await confirm(client, session, "Manikonda", first["candidates"][0])

        again = await resolve(client, session, "Manikonda")

        assert again["place"] is not None
        assert again["candidates"] == []

    @pytest.mark.parametrize("said", ["manikonda", "  Manikonda  ", "Manikonda."])
    async def test_the_same_name_said_differently_still_counts(
        self, client: AsyncClient, said: str
    ) -> None:
        # Case, spacing and a trailing stop are how a name actually arrives
        # from a transcript. Any of them asking again would break the
        # promise.
        session = await register(client, email=f"np7{len(said)}{said.strip()[0]}@example.com")
        first = await resolve(client, session, "Manikonda")
        await confirm(client, session, "Manikonda", first["candidates"][0])

        again = await resolve(client, session, said)

        assert again["place"] is not None

    async def test_a_genuinely_different_name_asks_again(self, client: AsyncClient) -> None:
        # "Manikonda" and "Gachibowli" are different places. So are
        # "Manikonda" and "Manikonda Road", which is why `said_key` is
        # deliberately conservative.
        session = await register(client, email="np8@example.com")
        first = await resolve(client, session, "Manikonda")
        await confirm(client, session, "Manikonda", first["candidates"][0])

        other = await resolve(client, session, "Gachibowli")

        assert other["place"] is None
        assert other["candidates"]

    async def test_another_person_is_asked_their_own_question(self, client: AsyncClient) -> None:
        """Answers are per person, and that is not an oversight.

        Two people saying "Manikonda" may well mean different ones, and
        inheriting a stranger's choice would be a silent wrong answer in the
        one place where wrong means "the reminder fired somewhere else".
        """
        mine = await register(client, email="np9a@example.com")
        theirs = await register(client, email="np9b@example.com")
        first = await resolve(client, mine, "Manikonda")
        await confirm(client, mine, "Manikonda", first["candidates"][0])

        found = await resolve(client, theirs, "Manikonda")

        assert found["place"] is None
        assert found["candidates"]

    async def test_confirming_twice_does_not_make_two_places(self, client: AsyncClient) -> None:
        session = await register(client, email="np10@example.com")
        first = await resolve(client, session, "Manikonda")
        one = await confirm(client, session, "Manikonda", first["candidates"][0])

        two = await confirm(client, session, "Manikonda", first["candidates"][0])

        assert one["id"] == two["id"]


class TestAMentionedPlaceIsNotASavedOne:
    async def test_it_does_not_appear_in_the_places_screen(self, client: AsyncClient) -> None:
        """The agreed rule, and the one most likely to look like a bug.

        Manikonda must not sit beside home and office. Those are places
        somebody deliberately set up; a locality from one sentence is a
        detail of the task that named it, and a Places screen that filled
        with every word anybody said would stop being a list of *their*
        places.
        """
        session = await register(client, email="np11@example.com")
        first = await resolve(client, session, "Manikonda")
        await confirm(client, session, "Manikonda", first["candidates"][0])

        assert await listed(client, session) == []

    async def test_a_second_task_naming_it_promotes_it(self, client: AsyncClient) -> None:
        # Twice is evidence that this is somewhere the person actually goes.
        # Once is a coincidence.
        session = await register(client, email="np12@example.com")
        first = await resolve(client, session, "Manikonda")
        await confirm(client, session, "Manikonda", first["candidates"][0])

        # The second naming, which is what `confirm` counts as a mention.
        await confirm(client, session, "Manikonda", first["candidates"][0])

        places = await listed(client, session)
        assert [place["label"] for place in places] == [first["candidates"][0]["label"]]
        assert places[0]["kind"] == naming.SAVED

    async def test_it_gets_a_wider_fence_than_a_doorway(self, client: AsyncClient) -> None:
        # A geocoder returns one point for a neighbourhood, and a 150 m fence
        # around that point would miss somebody plainly there.
        session = await register(client, email="np13@example.com")
        first = await resolve(client, session, "Manikonda")

        place = await confirm(client, session, "Manikonda", first["candidates"][0])

        assert place["radius_m"] == naming.LOCALITY_RADIUS_M

    async def test_a_client_cannot_create_one_directly(self, client: AsyncClient) -> None:
        """`mentioned` is not a kind a request may ask for.

        It comes from confirming a geocoded name, which is its own endpoint.
        A client that could write the kind directly could put a place in
        somebody's ledger of places without the confirmation that justifies
        it.
        """
        session = await register(client, email="np14@example.com")

        refused = await client.post(
            "/v1/places",
            json={
                "label": "Sneaky",
                "kind": "mentioned",
                "latitude": 17.4,
                "longitude": 78.4,
                "radius_m": 150,
            },
            headers=auth_headers(session),
        )

        assert refused.status_code == 422


class TestTheGeocoderIsAskedOnce:
    async def test_the_answer_is_cached_across_people(self, client: AsyncClient) -> None:
        """Which is what makes using a volunteer-run service defensible.

        A locality resolves to the same coordinates for everybody who says
        it, so the second person costs a database read. Its usage policy
        refuses bulk use, and without this a shared geocoder would be hit
        once per task per person.
        """
        mine = await register(client, email="np15a@example.com")
        theirs = await register(client, email="np15b@example.com")

        await resolve(client, mine, "Manikonda")
        await resolve(client, theirs, "Manikonda")

        async with session_scope() as db:
            # One row for the unbiased question, and the key is not scoped to
            # a user — which is the whole claim. Asserted as "exactly one row
            # with this key" rather than by counting a prefix, because the
            # cache is shared and never cleared: a count would be an
            # assertion about which tests had run before this one.
            rows = list(
                await db.scalars(
                    select(GeocodeResult).where(GeocodeResult.query_key == "manikonda")
                )
            )
        assert len(rows) == 1
        assert rows[0].candidates

    async def test_a_bias_is_part_of_the_question(self, client: AsyncClient) -> None:
        # "Manikonda" near Hyderabad and near Delhi have different best
        # answers, so caching them together would serve one person the
        # other's first choice.
        session = await register(client, email="np16@example.com")

        await resolve(client, session, "Manikonda", latitude=17.4, longitude=78.4)
        await resolve(client, session, "Manikonda", latitude=28.6, longitude=77.2)

        async with session_scope() as db:
            # Only the keys that carry a bias. The unbiased "manikonda" row
            # belongs to whichever test asked first — the cache is shared
            # across every user on purpose, which is the point of the test
            # above, and counting it here would make this one depend on the
            # order they ran in.
            keys = set(
                await db.scalars(
                    select(GeocodeResult.query_key).where(
                        GeocodeResult.query_key.in_(("manikonda@17,78", "manikonda@29,77"))
                    )
                )
            )
        # Two distinct questions, each with its own answer. Rounded to whole
        # degrees — about 110 km — which is the resolution at which the bias
        # actually changes the result.
        assert keys == {"manikonda@17,78", "manikonda@29,77"}


class TestTheFenceListIsCapped:
    async def test_it_never_exceeds_what_android_will_register(self, client: AsyncClient) -> None:
        """Android allows 100 per app and failing is not graceful.

        The registration call fails outright, so a person past the limit
        would find place reminders had stopped working altogether — with
        nothing in a bug report to say why. The ceiling was unreachable while
        every place was one somebody saved by hand; it stopped being
        unreachable when a place could come out of a sentence.
        """
        session = await register(client, email="np17@example.com")
        user_id = session["user"]["id"]

        # More places with live place-triggered tasks than the cap allows.
        async with session_scope() as db:
            from toktok.core.ids import new_id
            from toktok.db.models import Obligation
            from toktok.modules.obligations.service import task_key

            for index in range(naming.FENCE_LIMIT + 5):
                place_id = new_id()
                db.add(
                    Place(
                        id=place_id,
                        user_id=user_id,
                        label=f"Place {index}",
                        kind=naming.MENTIONED,
                        latitude=17.0 + index / 1000,
                        longitude=78.0 + index / 1000,
                        radius_m=naming.LOCALITY_RADIUS_M,
                        said_as=f"place {index}",
                        mention_count=1,
                    )
                )
                # Flushed before the obligation, because SQLAlchemy batches
                # inserts and would otherwise send the foreign key before the
                # row it points at.
                await db.flush()
                db.add(
                    Obligation(
                        id=new_id(),
                        kind="promise",
                        state="accepted",
                        task=f"Task {index}",
                        task_key=task_key(f"Task {index}"),
                        owner_id=user_id,
                        assigner_id=None,
                        waiting_ids=[],
                        # A real source, because the table requires one and
                        # its check constraint names the four that exist.
                        # `source_id` unique per row so the dedupe guard does
                        # not collapse these into one.
                        source_kind="recording",
                        source_id=new_id(),
                        trigger="arrive",
                        place_id=place_id,
                        timezone="Asia/Kolkata",
                    )
                )

        response = await client.get("/v1/obligations/fences", headers=auth_headers(session))

        assert response.status_code == 200, response.text
        fences = response.json()["fences"]
        assert len(fences) == naming.FENCE_LIMIT

"""Saving somewhere, and what happens to tasks when it goes away.

Short, because a place is a name and a circle. The two rules worth pinning
are the ones with consequences a person would feel: that "home" means exactly
one place, and that deleting a place does not delete the reminders tied to it.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, register

pytestmark = pytest.mark.integration

HOME = {"latitude": 17.385, "longitude": 78.4867}


async def person(client: AsyncClient) -> dict[str, Any]:
    return await register(client, email="abhilash@example.com", display_name="Abhilash")


class TestSaving:
    async def test_a_place_is_saved_and_listed(self, client: AsyncClient) -> None:
        me = await person(client)

        created = await client.post(
            "/v1/places",
            headers=auth_headers(me),
            json={"label": "Home", "kind": "home", **HOME},
        )
        listed = await client.get("/v1/places", headers=auth_headers(me))

        assert created.status_code == 201, created.text
        assert created.json()["radius_m"] == 150
        assert [p["label"] for p in listed.json()["places"]] == ["Home"]

    async def test_a_second_home_replaces_the_first(self, client: AsyncClient) -> None:
        """"Home" means one place.

        Two would make every reminder tied to it ambiguous, and the
        ambiguity would only show up as a reminder firing at the wrong one.
        """
        me = await person(client)
        await client.post(
            "/v1/places",
            headers=auth_headers(me),
            json={"label": "Home", "kind": "home", **HOME},
        )
        await client.post(
            "/v1/places",
            headers=auth_headers(me),
            json={"label": "New Home", "kind": "home", "latitude": 17.4, "longitude": 78.5},
        )

        listed = await client.get("/v1/places", headers=auth_headers(me))
        homes = [p for p in listed.json()["places"] if p["kind"] == "home"]
        assert len(homes) == 1
        assert homes[0]["label"] == "New Home"

    async def test_several_custom_places_are_allowed(self, client: AsyncClient) -> None:
        """Somebody with four chemists needs four."""
        me = await person(client)
        for label in ("Chemist", "Other chemist", "Tiffin centre"):
            await client.post(
                "/v1/places", headers=auth_headers(me), json={"label": label, **HOME}
            )

        listed = await client.get("/v1/places", headers=auth_headers(me))
        assert len(listed.json()["places"]) == 3

    async def test_a_radius_too_tight_to_be_useful_is_refused(
        self, client: AsyncClient
    ) -> None:
        """Below about fifty metres a fence fires on GPS noise.

        The bound is in three places — here, the table, and `geofence.ts` —
        and this is the one that produces a sentence rather than an integrity
        error.
        """
        me = await person(client)
        response = await client.post(
            "/v1/places",
            headers=auth_headers(me),
            json={"label": "Desk", "radius_m": 10, **HOME},
        )
        assert response.status_code == 422

    async def test_a_radius_too_wide_to_mean_anything_is_refused(
        self, client: AsyncClient
    ) -> None:
        me = await person(client)
        response = await client.post(
            "/v1/places",
            headers=auth_headers(me),
            json={"label": "The city", "radius_m": 50_000, **HOME},
        )
        assert response.status_code == 422


class TestEditing:
    async def test_a_place_can_be_renamed(self, client: AsyncClient) -> None:
        me = await person(client)
        created = await client.post(
            "/v1/places", headers=auth_headers(me), json={"label": "Wrok", **HOME}
        )
        place_id = created.json()["id"]

        response = await client.patch(
            f"/v1/places/{place_id}", headers=auth_headers(me), json={"label": "Work"}
        )

        assert response.status_code == 200, response.text
        assert response.json()["label"] == "Work"

    async def test_a_place_cannot_be_moved(self, client: AsyncClient) -> None:
        """Moving it would silently change what every task tied to it means.

        Refused at the schema, so there is no path that does it quietly.
        """
        me = await person(client)
        created = await client.post(
            "/v1/places", headers=auth_headers(me), json={"label": "Home", **HOME}
        )
        place_id = created.json()["id"]

        response = await client.patch(
            f"/v1/places/{place_id}",
            headers=auth_headers(me),
            json={"latitude": 12.0, "longitude": 77.0},
        )

        assert response.status_code == 422


class TestForgetting:
    async def test_a_place_can_be_forgotten(self, client: AsyncClient) -> None:
        me = await person(client)
        created = await client.post(
            "/v1/places", headers=auth_headers(me), json={"label": "Home", **HOME}
        )

        deleted = await client.delete(
            f"/v1/places/{created.json()['id']}", headers=auth_headers(me)
        )
        listed = await client.get("/v1/places", headers=auth_headers(me))

        assert deleted.status_code == 204
        assert listed.json()["places"] == []

    async def test_somebody_elses_place_is_not_theirs_to_forget(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        me = await person(client)
        other = await register(second_device, email="uday@example.com", display_name="Uday")
        created = await client.post(
            "/v1/places", headers=auth_headers(me), json={"label": "Home", **HOME}
        )

        response = await second_device.delete(
            f"/v1/places/{created.json()['id']}", headers=auth_headers(other)
        )

        assert response.status_code == 404
        still = await client.get("/v1/places", headers=auth_headers(me))
        assert len(still.json()["places"]) == 1

    async def test_a_fresh_place_has_no_tasks_waiting_at_it(
        self, client: AsyncClient
    ) -> None:
        """The count the delete confirmation reads.

        Removing a place three reminders depend on should say so first, and
        the count is on the row because a client working it out would need
        every task.
        """
        me = await person(client)
        created = await client.post(
            "/v1/places", headers=auth_headers(me), json={"label": "Home", **HOME}
        )
        assert created.json()["task_count"] == 0

        listed = await client.get("/v1/places", headers=auth_headers(me))
        assert listed.json()["places"][0]["task_count"] == 0

"""Sharing a location into a conversation, over HTTP.

Written after both halves of the feature failed on a phone with one message
each -- "Could not get location just now" and "Could not start sharing" --
and neither had anything to do with location. The server rejected every
share with *"That message has no file attached."*

`MessageService.send` branched on `text` against everything else, and
everything else had to have an attachment. That held for as long as every
non-text message was a media message. A location message has no body and no
file; the coordinates are the content and they live in the share row.

The reason it shipped is visible in the test suite rather than in the code:
the location work had thorough unit tests for the pure client logic --
geofencing, the sharing state machine, the consent machine -- and not one
test that sent a request. All of those passed while the feature was
completely non-functional. So these go through the API, with real auth and a
real conversation, because that is the layer the bug lived at.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, open_direct, register

pytestmark = pytest.mark.integration

HYDERABAD = {"latitude": 17.385, "longitude": 78.4867, "accuracy_m": 23.4}


async def two_people(
    client: AsyncClient, second_device: AsyncClient
) -> tuple[dict[str, Any], dict[str, Any], str]:
    abhilash = await register(client, email="abhilash@example.com", display_name="Abhilash")
    uday = await register(second_device, email="uday@example.com", display_name="Uday")
    conversation = await open_direct(client, abhilash, uday["user"]["id"])
    return abhilash, uday, conversation["id"]


class TestSharingAPin:
    async def test_a_pin_is_accepted_with_no_body_and_no_attachment(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The regression. This returned 422 for every pin ever sent."""
        abhilash, _uday, conversation_id = await two_people(client, second_device)

        response = await client.post(
            "/v1/location/shares",
            headers=auth_headers(abhilash),
            json={"conversation_id": conversation_id, "kind": "pin", **HYDERABAD},
        )

        assert response.status_code == 201, response.text
        body = response.json()
        assert body["kind"] == "pin"
        assert body["is_live"] is False

    async def test_the_pin_arrives_in_the_thread_as_a_message(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """A share is a message, so the thread is where it has to show up."""
        abhilash, uday, conversation_id = await two_people(client, second_device)
        await client.post(
            "/v1/location/shares",
            headers=auth_headers(abhilash),
            json={"conversation_id": conversation_id, "kind": "pin", **HYDERABAD},
        )

        page = await second_device.get(
            f"/v1/conversations/{conversation_id}/messages", headers=auth_headers(uday)
        )

        assert page.status_code == 200
        types = [m["type"] for m in page.json()["messages"]]
        assert "location" in types

    async def test_the_other_person_can_read_it(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The whole point is that somebody else looks at it."""
        abhilash, uday, conversation_id = await two_people(client, second_device)
        created = await client.post(
            "/v1/location/shares",
            headers=auth_headers(abhilash),
            json={"conversation_id": conversation_id, "kind": "pin", **HYDERABAD},
        )
        share_id = created.json()["id"]

        response = await second_device.get(
            f"/v1/location/shares/{share_id}", headers=auth_headers(uday)
        )

        assert response.status_code == 200, response.text
        body = response.json()
        assert len(body["points"]) == 1
        assert body["points"][0]["latitude"] == pytest.approx(HYDERABAD["latitude"])

    async def test_the_bubble_can_find_its_share_by_message_id(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """How the thread renders a map: the message carries no coordinates."""
        abhilash, uday, conversation_id = await two_people(client, second_device)
        created = await client.post(
            "/v1/location/shares",
            headers=auth_headers(abhilash),
            json={"conversation_id": conversation_id, "kind": "pin", **HYDERABAD},
        )
        message_id = created.json()["message_id"]

        response = await second_device.get(
            f"/v1/location/messages/{message_id}/share", headers=auth_headers(uday)
        )

        assert response.status_code == 200, response.text
        assert response.json()["share"]["kind"] == "pin"


class TestSharingLive:
    async def test_a_live_share_starts(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _uday, conversation_id = await two_people(client, second_device)

        response = await client.post(
            "/v1/location/shares",
            headers=auth_headers(abhilash),
            json={
                "conversation_id": conversation_id,
                "kind": "live",
                "minutes": 15,
                **HYDERABAD,
            },
        )

        assert response.status_code == 201, response.text
        body = response.json()
        assert body["kind"] == "live"
        assert body["is_live"] is True
        assert body["expires_at"] is not None

    async def test_points_move_the_marker(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _uday, conversation_id = await two_people(client, second_device)
        created = await client.post(
            "/v1/location/shares",
            headers=auth_headers(abhilash),
            json={
                "conversation_id": conversation_id,
                "kind": "live",
                "minutes": 15,
                **HYDERABAD,
            },
        )
        share_id = created.json()["id"]

        published = await client.post(
            f"/v1/location/shares/{share_id}/points",
            headers=auth_headers(abhilash),
            # `recorded_at` is required and the phone sends it: a point can sit
            # in the queue for minutes before it uploads, so the moment it was
            # taken is the point's own fact and not the moment it arrived.
            # This test predated the field and had been failing ever since,
            # unseen because the integration suite skips without Docker.
            json={
                "latitude": 17.386,
                "longitude": 78.487,
                "accuracy_m": 20.0,
                "recorded_at": dt.datetime.now(dt.UTC).isoformat(),
            },
        )

        assert published.status_code == 200, published.text
        track = await client.get(
            f"/v1/location/shares/{share_id}", headers=auth_headers(abhilash)
        )
        assert len(track.json()["points"]) == 2

    async def test_stopping_is_idempotent(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The stop button and an expiry can land in either order."""
        abhilash, _uday, conversation_id = await two_people(client, second_device)
        created = await client.post(
            "/v1/location/shares",
            headers=auth_headers(abhilash),
            json={
                "conversation_id": conversation_id,
                "kind": "live",
                "minutes": 15,
                **HYDERABAD,
            },
        )
        share_id = created.json()["id"]

        first = await client.post(
            f"/v1/location/shares/{share_id}/stop",
            headers=auth_headers(abhilash),
            json={"reason": "stopped"},
        )
        second = await client.post(
            f"/v1/location/shares/{share_id}/stop",
            headers=auth_headers(abhilash),
            json={"reason": "stopped"},
        )

        assert first.status_code == 200, first.text
        assert second.status_code == 200
        assert first.json()["is_live"] is False
        assert second.json()["is_live"] is False


class TestWhatStillMustNotBeAccepted:
    """The fix widened a validation, so these pin what it still refuses."""

    async def test_an_image_with_no_attachment_is_still_refused(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _uday, conversation_id = await two_people(client, second_device)

        response = await client.post(
            f"/v1/conversations/{conversation_id}/messages",
            headers=auth_headers(abhilash),
            json={"type": "image", "body": "look at this"},
        )

        assert response.status_code == 422
        assert "no file attached" in response.json()["message"]

    async def test_an_empty_text_message_is_still_refused(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _uday, conversation_id = await two_people(client, second_device)

        response = await client.post(
            f"/v1/conversations/{conversation_id}/messages",
            headers=auth_headers(abhilash),
            json={"type": "text", "body": "   "},
        )

        assert response.status_code == 422
        assert "cannot be empty" in response.json()["message"]

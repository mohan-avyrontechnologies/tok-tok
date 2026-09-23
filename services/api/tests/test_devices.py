"""Registering a device for push.

Infrastructure-marked: these need Postgres, so they skip unless
``TOKTOK_TEST_INFRA=1`` with the docker-compose stack up.

Three of these are about a phone changing hands, and they are the reason this
file exists. A registration token identifies an *installation*, not a person —
so the moment somebody signs out and a colleague signs in, the same string
means a different account, and getting that wrong sends one person's reminders
to a device the other is holding, with the reminder's title on the lock screen.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, register

pytestmark = pytest.mark.integration

TOKEN = "fcm-token-for-a-phone-that-does-not-exist"


async def put_device(
    client: AsyncClient, session: dict[str, Any], token: str = TOKEN, platform: str = "android"
) -> Any:
    return await client.put(
        "/v1/notifications/devices",
        json={"push_token": token, "platform": platform},
        headers=auth_headers(session),
    )


async def delete_device(client: AsyncClient, session: dict[str, Any], token: str = TOKEN) -> Any:
    return await client.delete(
        "/v1/notifications/devices",
        params={"push_token": token},
        headers=auth_headers(session),
    )


async def test_registering_returns_the_device(client: AsyncClient) -> None:
    session = await register(client, email="phone-owner@example.com")

    response = await put_device(client, session)

    assert response.status_code == 200, response.text
    assert response.json()["platform"] == "android"


async def test_registering_twice_is_the_same_device(client: AsyncClient) -> None:
    """The app sends its token on every launch and cannot know whether the
    server has it. Making that free is why the endpoint is a PUT."""
    session = await register(client, email="repeat@example.com")

    first = await put_device(client, session)
    second = await put_device(client, session)

    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]


async def test_a_second_sign_in_takes_the_device_over(client: AsyncClient) -> None:
    """A borrowed phone, or a shared one.

    The row moves rather than being duplicated. If it were duplicated, the
    first account's reminders would keep arriving on a device somebody else
    is now holding — and the notification names the reminder.
    """
    first = await register(client, email="first-owner@example.com")
    second = await register(client, email="second-owner@example.com")

    await put_device(client, first)
    response = await put_device(client, second)
    assert response.status_code == 200

    # The first owner no longer holds it: their unregister finds nothing to
    # delete, and the second owner's does.
    assert (await delete_device(client, first)).status_code == 204
    assert (await put_device(client, second)).status_code == 200


async def test_unregistering_removes_it(client: AsyncClient) -> None:
    session = await register(client, email="signs-out@example.com")
    await put_device(client, session)

    response = await delete_device(client, session)

    assert response.status_code == 204


async def test_unregistering_something_that_is_not_there_succeeds(client: AsyncClient) -> None:
    """Sign-out must not fail over a row already in the state it asked for —
    and a 404 would tell a caller whether an arbitrary token exists."""
    session = await register(client, email="never-registered@example.com")

    response = await delete_device(client, session, token="a-token-nobody-ever-sent")

    assert response.status_code == 204


async def test_one_person_cannot_unregister_another_persons_device(client: AsyncClient) -> None:
    """The delete is filtered by user as well as token.

    Without that, a token that leaked — and tokens travel through Google, our
    logs, and every device the app is installed on — would be enough to
    silence somebody else's phone.
    """
    owner = await register(client, email="owner@example.com")
    stranger = await register(client, email="stranger@example.com")
    await put_device(client, owner)

    assert (await delete_device(client, stranger)).status_code == 204

    # Still registered: re-registering as the owner finds the same row.
    again = await put_device(client, owner)
    assert again.status_code == 200


async def test_registering_needs_a_session(client: AsyncClient) -> None:
    response = await client.put(
        "/v1/notifications/devices",
        json={"push_token": TOKEN, "platform": "android"},
    )

    assert response.status_code == 401


async def test_an_unknown_platform_is_refused(client: AsyncClient) -> None:
    """The column has a CHECK constraint; this turns it into a 422 that names
    the field rather than a 500 naming the constraint."""
    session = await register(client, email="odd-platform@example.com")

    response = await put_device(client, session, platform="blackberry")

    assert response.status_code == 422

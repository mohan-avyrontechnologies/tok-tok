"""Getting somebody back into their account.

What is worth pinning here is not that a reset link works — that is the easy
half — but the refusals around it: that a spent link stays spent, that an
expired one is indistinguishable from a forged one, that a normal user cannot
issue themselves credentials for somebody else, and above all that every
route through this module ends every existing session. A password change that
leaves a stolen session alive has not taken the account back.
"""

from __future__ import annotations

import datetime as dt

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from tests.conftest import DEFAULT_PASSWORD, auth_headers, register
from tests.test_admin import admin_session
from toktok.db.models import PasswordReset
from toktok.db.session import session_scope

pytestmark = pytest.mark.integration

NEW_PASSWORD = "a-brand-new-secret-99"


async def sign_in(client: AsyncClient, email: str, password: str) -> int:
    response = await client.post(
        "/v1/auth/login",
        json={"email": email, "password": password, "platform": "web"},
    )
    return response.status_code


class TestResetLink:
    async def test_an_admin_can_mint_a_link_and_the_person_sets_their_own_password(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The whole journey, because each half is useless without the other."""
        locked_out = await register(second_device, email="uday@example.com", display_name="Uday")
        headers = await admin_session(client)

        issued = await client.post(
            f"/v1/admin/users/{locked_out['user']['id']}/reset-link", headers=headers
        )
        body = issued.json()
        assert issued.status_code == 201
        assert body["token"] in body["url"]
        assert body["url"].endswith(f"/reset-password?token={body['token']}")

        # Unauthenticated: being locked out is the reason somebody is here.
        redeemed = await second_device.post(
            "/v1/auth/password/reset", json={"token": body["token"], "password": NEW_PASSWORD}
        )
        assert redeemed.status_code == 204

        assert await sign_in(second_device, "uday@example.com", NEW_PASSWORD) == 200
        assert await sign_in(second_device, "uday@example.com", DEFAULT_PASSWORD) == 401

    async def test_the_link_points_at_the_front_end_the_admin_is_using(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Next.js moves to :3001 when :3000 is taken, and a link built from
        the configured origin would then point at nothing."""
        subject = await register(second_device, email="uday@example.com")
        headers = await admin_session(client)

        issued = await client.post(
            f"/v1/admin/users/{subject['user']['id']}/reset-link",
            headers={**headers, "Origin": "http://localhost:3001"},
        )
        assert issued.json()["url"].startswith("http://localhost:3001/reset-password")

    async def test_a_forged_origin_does_not_decide_where_the_link_points(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The header is attacker-controlled, so it is honoured only when CORS
        would already have accepted it."""
        subject = await register(second_device, email="uday@example.com")
        headers = await admin_session(client)

        issued = await client.post(
            f"/v1/admin/users/{subject['user']['id']}/reset-link",
            headers={**headers, "Origin": "https://not-tok-tok.example"},
        )
        assert not issued.json()["url"].startswith("https://not-tok-tok.example")

    async def test_the_raw_token_is_not_what_is_stored(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """A leaked database dump must not be a pile of working reset links."""
        subject = await register(second_device, email="uday@example.com")
        headers = await admin_session(client)
        token = (
            await client.post(
                f"/v1/admin/users/{subject['user']['id']}/reset-link", headers=headers
            )
        ).json()["token"]

        async with session_scope() as db:
            stored = await db.scalar(select(PasswordReset.token_hash))

        assert stored is not None
        assert token not in stored

    async def test_a_link_can_only_be_spent_once(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        subject = await register(second_device, email="uday@example.com")
        headers = await admin_session(client)
        token = (
            await client.post(
                f"/v1/admin/users/{subject['user']['id']}/reset-link", headers=headers
            )
        ).json()["token"]

        first = await second_device.post(
            "/v1/auth/password/reset", json={"token": token, "password": NEW_PASSWORD}
        )
        second = await second_device.post(
            "/v1/auth/password/reset", json={"token": token, "password": "another-one-entirely-7"}
        )

        assert first.status_code == 204
        assert second.status_code == 422
        # The second attempt must not have taken effect.
        assert await sign_in(second_device, "uday@example.com", NEW_PASSWORD) == 200

    async def test_issuing_a_second_link_voids_the_first(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Two live tickets means the older one is a loose end nobody tracks."""
        subject = await register(second_device, email="uday@example.com")
        headers = await admin_session(client)
        url = f"/v1/admin/users/{subject['user']['id']}/reset-link"

        stale = (await client.post(url, headers=headers)).json()["token"]
        fresh = (await client.post(url, headers=headers)).json()["token"]

        assert (
            await second_device.post(
                "/v1/auth/password/reset", json={"token": stale, "password": NEW_PASSWORD}
            )
        ).status_code == 422
        assert (
            await second_device.post(
                "/v1/auth/password/reset", json={"token": fresh, "password": NEW_PASSWORD}
            )
        ).status_code == 204

    async def test_an_expired_link_is_refused(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        subject = await register(second_device, email="uday@example.com")
        headers = await admin_session(client)
        token = (
            await client.post(
                f"/v1/admin/users/{subject['user']['id']}/reset-link", headers=headers
            )
        ).json()["token"]

        async with session_scope() as db:
            await db.execute(
                update(PasswordReset).values(
                    expires_at=dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1)
                )
            )

        response = await second_device.post(
            "/v1/auth/password/reset", json={"token": token, "password": NEW_PASSWORD}
        )
        assert response.status_code == 422

    async def test_every_failure_reads_the_same(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Otherwise the endpoint reports which links had once been real."""
        subject = await register(second_device, email="uday@example.com")
        headers = await admin_session(client)
        token = (
            await client.post(
                f"/v1/admin/users/{subject['user']['id']}/reset-link", headers=headers
            )
        ).json()["token"]
        await second_device.post(
            "/v1/auth/password/reset", json={"token": token, "password": NEW_PASSWORD}
        )

        spent = await second_device.post(
            "/v1/auth/password/reset", json={"token": token, "password": NEW_PASSWORD}
        )
        forged = await second_device.post(
            "/v1/auth/password/reset", json={"token": "x" * 40, "password": NEW_PASSWORD}
        )

        assert spent.json()["message"] == forged.json()["message"]

    async def test_redeeming_ends_every_existing_session(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The point of a reset is that whoever had the account no longer does."""
        # Registered as a native client so the refresh token comes back in the
        # body and the test can try to spend it; web keeps it in a cookie.
        session = await register(second_device, email="uday@example.com", platform="android")
        headers = await admin_session(client)
        token = (
            await client.post(
                f"/v1/admin/users/{session['user']['id']}/reset-link", headers=headers
            )
        ).json()["token"]

        await second_device.post(
            "/v1/auth/password/reset", json={"token": token, "password": NEW_PASSWORD}
        )

        refreshed = await second_device.post(
            "/v1/auth/refresh",
            json={"refresh_token": session["refresh_token"], "platform": "android"},
        )
        assert refreshed.status_code == 401


class TestTemporaryPassword:
    async def test_it_is_returned_once_and_actually_works(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        subject = await register(second_device, email="uday@example.com")
        headers = await admin_session(client)

        response = await client.post(
            f"/v1/admin/users/{subject['user']['id']}/temporary-password", headers=headers
        )
        body = response.json()

        assert response.status_code == 201
        assert await sign_in(second_device, "uday@example.com", body["password"]) == 200
        assert await sign_in(second_device, "uday@example.com", DEFAULT_PASSWORD) == 401

    async def test_it_can_be_dictated(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Words and digits, because this gets read down a phone line."""
        subject = await register(second_device, email="uday@example.com")
        headers = await admin_session(client)

        password = (
            await client.post(
                f"/v1/admin/users/{subject['user']['id']}/temporary-password", headers=headers
            )
        ).json()["password"]

        words = password.split("-")
        assert len(words) == 4
        assert all(w.isalpha() for w in words[:3])
        assert words[3].isdigit()

    async def test_it_voids_an_outstanding_reset_link(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The credential the link was issued against no longer exists."""
        subject = await register(second_device, email="uday@example.com")
        headers = await admin_session(client)
        token = (
            await client.post(
                f"/v1/admin/users/{subject['user']['id']}/reset-link", headers=headers
            )
        ).json()["token"]
        await client.post(
            f"/v1/admin/users/{subject['user']['id']}/temporary-password", headers=headers
        )

        response = await second_device.post(
            "/v1/auth/password/reset", json={"token": token, "password": NEW_PASSWORD}
        )
        assert response.status_code == 422

    async def test_it_ends_every_existing_session(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        session = await register(second_device, email="uday@example.com", platform="android")
        headers = await admin_session(client)

        response = await client.post(
            f"/v1/admin/users/{session['user']['id']}/temporary-password", headers=headers
        )

        assert response.json()["sessions_revoked"] >= 1
        refreshed = await second_device.post(
            "/v1/auth/refresh",
            json={"refresh_token": session["refresh_token"], "platform": "android"},
        )
        assert refreshed.status_code == 401


class TestWhoMayIssueCredentials:
    async def test_a_normal_user_cannot_mint_a_reset_link(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Otherwise every account is one request away from being taken."""
        victim = await register(second_device, email="uday@example.com")
        attacker = await register(client, email="mallory@example.com")

        for path in ("reset-link", "temporary-password"):
            response = await client.post(
                f"/v1/admin/users/{victim['user']['id']}/{path}",
                headers=auth_headers(attacker),
            )
            # 404, not 403: the admin surface does not confirm it exists to
            # somebody who may not use it.
            assert response.status_code == 404, path

    async def test_an_unknown_user_is_a_404(self, client: AsyncClient) -> None:
        headers = await admin_session(client)
        response = await client.post(
            "/v1/admin/users/01J000000000000000000000ZZ/temporary-password", headers=headers
        )
        assert response.status_code == 404


class TestChangingYourOwn:
    async def test_it_takes_the_current_password(self, client: AsyncClient) -> None:
        session = await register(client)
        response = await client.post(
            "/v1/auth/password/change",
            json={"current_password": DEFAULT_PASSWORD, "new_password": NEW_PASSWORD},
            headers=auth_headers(session),
        )

        assert response.status_code == 204
        assert await sign_in(client, "abhilash@example.com", NEW_PASSWORD) == 200

    async def test_the_wrong_current_password_is_refused(self, client: AsyncClient) -> None:
        """An unattended browser is the ordinary way a session goes astray."""
        session = await register(client)
        response = await client.post(
            "/v1/auth/password/change",
            json={"current_password": "not-it-at-all", "new_password": NEW_PASSWORD},
            headers=auth_headers(session),
        )

        assert response.status_code == 422
        assert await sign_in(client, "abhilash@example.com", DEFAULT_PASSWORD) == 200

    async def test_the_same_password_again_is_not_a_change(self, client: AsyncClient) -> None:
        session = await register(client)
        response = await client.post(
            "/v1/auth/password/change",
            json={"current_password": DEFAULT_PASSWORD, "new_password": DEFAULT_PASSWORD},
            headers=auth_headers(session),
        )
        assert response.status_code == 422

    async def test_it_requires_a_session(self, client: AsyncClient) -> None:
        response = await client.post(
            "/v1/auth/password/change",
            json={"current_password": DEFAULT_PASSWORD, "new_password": NEW_PASSWORD},
        )
        assert response.status_code == 401

    async def test_it_ends_the_session_it_was_made_from(self, client: AsyncClient) -> None:
        """Including this one. Signing back in once is the price of knowing
        nothing else still holds the account."""
        session = await register(client, platform="android")
        await client.post(
            "/v1/auth/password/change",
            json={"current_password": DEFAULT_PASSWORD, "new_password": NEW_PASSWORD},
            headers=auth_headers(session),
        )

        refreshed = await client.post(
            "/v1/auth/refresh",
            json={"refresh_token": session["refresh_token"], "platform": "android"},
        )
        assert refreshed.status_code == 401

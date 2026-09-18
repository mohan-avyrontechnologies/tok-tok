"""The identity surface, end to end against real Postgres and Redis."""

from __future__ import annotations

import datetime as dt

import pytest
from httpx import AsyncClient
from sqlalchemy import update

from tests.conftest import DEFAULT_PASSWORD, auth_headers, register
from toktok.core.security import hash_refresh_token
from toktok.db.models import RefreshToken
from toktok.db.session import session_scope
from toktok.modules.auth.router import REFRESH_COOKIE
from toktok.modules.auth.service import REPLAY_GRACE

pytestmark = pytest.mark.integration


async def age_rotation(refresh_token: str, by: dt.timedelta) -> None:
    """Backdate a token's revocation so the grace window has elapsed.

    Beats sleeping for the real duration in a test suite.
    """
    async with session_scope() as db:
        await db.execute(
            update(RefreshToken)
            .where(RefreshToken.token_hash == hash_refresh_token(refresh_token))
            .values(revoked_at=dt.datetime.now(dt.UTC) - by)
        )


class TestRegistration:
    async def test_creates_an_account_and_signs_in(self, client: AsyncClient) -> None:
        session = await register(client)
        assert session["user"]["display_name"] == "Abhilash"
        assert session["user"]["email"] == "abhilash@example.com"
        assert session["token_type"] == "bearer"
        assert session["expires_in"] > 0

    async def test_web_never_receives_the_refresh_token_in_the_body(
        self, client: AsyncClient
    ) -> None:
        """The browser's JavaScript must not be able to read it."""
        session = await register(client, platform="web")
        assert session["refresh_token"] is None
        assert REFRESH_COOKIE in client.cookies

    async def test_native_receives_the_refresh_token_in_the_body(self, client: AsyncClient) -> None:
        """A native app has no cookie jar we control."""
        session = await register(client, platform="android")
        assert session["refresh_token"]

    async def test_email_is_normalised(self, client: AsyncClient) -> None:
        session = await register(client, email="  ABHILASH@Example.COM ")
        assert session["user"]["email"] == "abhilash@example.com"

    async def test_rejects_a_duplicate_email(self, client: AsyncClient) -> None:
        await register(client)
        response = await client.post(
            "/v1/auth/register",
            json={
                "email": "abhilash@example.com",
                "password": DEFAULT_PASSWORD,
                "display_name": "Someone Else",
            },
        )
        assert response.status_code == 409
        assert response.json()["code"] == "conflict"

    async def test_rejects_a_short_password(self, client: AsyncClient) -> None:
        response = await client.post(
            "/v1/auth/register",
            json={"email": "x@example.com", "password": "short", "display_name": "X"},
        )
        assert response.status_code == 422

    async def test_seeds_name_variants_with_the_display_name(self, client: AsyncClient) -> None:
        """P5's resolver searches these; the column must never start empty."""
        session = await register(client, display_name="Uday")
        profile = await client.get("/v1/users/me", headers=auth_headers(session))
        assert profile.json()["name_variants"] == ["Uday"]


class TestLogin:
    async def test_accepts_correct_credentials(self, client: AsyncClient) -> None:
        await register(client)
        response = await client.post(
            "/v1/auth/login",
            json={"email": "abhilash@example.com", "password": DEFAULT_PASSWORD},
        )
        assert response.status_code == 200
        assert response.json()["user"]["display_name"] == "Abhilash"

    @pytest.mark.parametrize(
        ("email", "password"),
        [
            ("abhilash@example.com", "the-wrong-passphrase"),
            ("nobody@example.com", DEFAULT_PASSWORD),
        ],
        ids=["wrong password", "no such account"],
    )
    async def test_does_not_reveal_which_half_was_wrong(
        self, client: AsyncClient, email: str, password: str
    ) -> None:
        """Both failures must look identical, or login enumerates accounts."""
        await register(client)
        response = await client.post("/v1/auth/login", json={"email": email, "password": password})
        assert response.status_code == 401
        assert response.json()["message"] == "That email or password is not correct."

    async def test_signing_in_on_a_second_device_leaves_the_first_working(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """P1's exit criterion: two devices, two independent sessions."""
        first = await register(client)

        second = await second_device.post(
            "/v1/auth/login",
            json={"email": "abhilash@example.com", "password": DEFAULT_PASSWORD},
        )
        assert second.status_code == 200

        # The original access token still works.
        still_valid = await client.get("/v1/auth/me", headers=auth_headers(first))
        assert still_valid.status_code == 200

        # And the original refresh cookie still rotates.
        rotated = await client.post("/v1/auth/refresh", json={})
        assert rotated.status_code == 200


class TestRefreshRotation:
    async def test_refresh_issues_a_new_session(self, client: AsyncClient) -> None:
        await register(client)
        response = await client.post("/v1/auth/refresh", json={})
        assert response.status_code == 200
        assert response.json()["access_token"]

    async def test_native_rotation_returns_a_different_token(self, client: AsyncClient) -> None:
        session = await register(client, platform="android")
        first = session["refresh_token"]

        response = await client.post(
            "/v1/auth/refresh", json={"refresh_token": first, "platform": "android"}
        )
        assert response.status_code == 200
        assert response.json()["refresh_token"] != first

    async def test_a_rotated_token_cannot_be_used_again(self, client: AsyncClient) -> None:
        session = await register(client, platform="android")
        first = session["refresh_token"]

        await client.post("/v1/auth/refresh", json={"refresh_token": first, "platform": "android"})
        replay = await client.post(
            "/v1/auth/refresh", json={"refresh_token": first, "platform": "android"}
        )
        assert replay.status_code == 401

    async def test_a_racing_replay_does_not_end_other_sessions(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Two honest requests can carry the same token.

        A client that fires refresh twice — React StrictMode, two tabs
        restoring at once, a retry after a timeout — replays a token the
        first call has just spent. Treating that as theft would sign the
        person out of every device because their own app raced itself.
        """
        session = await register(client, platform="android")
        first = session["refresh_token"]

        other = await second_device.post(
            "/v1/auth/login",
            json={
                "email": "abhilash@example.com",
                "password": DEFAULT_PASSWORD,
                "platform": "android",
            },
        )
        other_refresh = other.json()["refresh_token"]

        rotated = await client.post(
            "/v1/auth/refresh", json={"refresh_token": first, "platform": "android"}
        )
        successor = rotated.json()["refresh_token"]

        # The replay lands immediately, well inside the grace window.
        replay = await client.post(
            "/v1/auth/refresh", json={"refresh_token": first, "platform": "android"}
        )
        assert replay.status_code == 401
        assert "crossed with another" in replay.json()["message"]

        # Both live sessions survive, which is the whole point.
        for token in (successor, other_refresh):
            follow_up = await client.post(
                "/v1/auth/refresh", json={"refresh_token": token, "platform": "android"}
            )
            assert follow_up.status_code == 200

    async def test_reuse_revokes_every_session_for_that_user(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """A replayed token means a stolen one. We cannot tell which session
        is the attacker's, so all of them end."""
        session = await register(client, platform="android")
        first = session["refresh_token"]

        other = await second_device.post(
            "/v1/auth/login",
            json={
                "email": "abhilash@example.com",
                "password": DEFAULT_PASSWORD,
                "platform": "android",
            },
        )
        other_refresh = other.json()["refresh_token"]

        # Rotate once legitimately, then replay the spent token.
        rotated = await client.post(
            "/v1/auth/refresh", json={"refresh_token": first, "platform": "android"}
        )
        newest = rotated.json()["refresh_token"]

        # Age the rotation past the race grace window, so this replay is
        # unambiguously a stolen token rather than a client racing itself.
        await age_rotation(first, REPLAY_GRACE + dt.timedelta(seconds=5))

        replay = await client.post(
            "/v1/auth/refresh", json={"refresh_token": first, "platform": "android"}
        )
        assert replay.status_code == 401
        assert "already used" in replay.json()["message"]

        # The unrelated device is now signed out too — that is the point.
        for token in (newest, other_refresh):
            follow_up = await client.post(
                "/v1/auth/refresh", json={"refresh_token": token, "platform": "android"}
            )
            assert follow_up.status_code == 401

    async def test_a_signed_out_token_does_not_end_other_sessions(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """A stale client retrying after sign-out is not an attack.

        Only a *rotated* token coming back means compromise. Treating a
        signed-out one the same way would mean signing out on your phone
        also signs you out of your laptop.
        """
        session = await register(client, platform="android")
        other = await second_device.post(
            "/v1/auth/login",
            json={
                "email": "abhilash@example.com",
                "password": DEFAULT_PASSWORD,
                "platform": "android",
            },
        )
        other_refresh = other.json()["refresh_token"]

        await client.post(
            "/v1/auth/logout",
            json={"refresh_token": session["refresh_token"]},
            headers=auth_headers(session),
        )

        stale_retry = await client.post(
            "/v1/auth/refresh",
            json={"refresh_token": session["refresh_token"], "platform": "android"},
        )
        assert stale_retry.status_code == 401
        assert "already used" not in stale_retry.json()["message"]

        survivor = await second_device.post(
            "/v1/auth/refresh",
            json={"refresh_token": other_refresh, "platform": "android"},
        )
        assert survivor.status_code == 200

    async def test_rejects_an_unknown_token(self, client: AsyncClient) -> None:
        response = await client.post(
            "/v1/auth/refresh",
            json={"refresh_token": "not-a-real-token", "platform": "android"},
        )
        assert response.status_code == 401

    async def test_requires_a_token_from_somewhere(self, client: AsyncClient) -> None:
        response = await client.post("/v1/auth/refresh", json={})
        assert response.status_code == 401


class TestAccessTokens:
    async def test_me_requires_a_token(self, client: AsyncClient) -> None:
        response = await client.get("/v1/auth/me")
        assert response.status_code == 401

    async def test_rejects_a_refresh_token_as_a_bearer(self, client: AsyncClient) -> None:
        """Presenting a refresh token where an access token belongs must fail."""
        session = await register(client, platform="android")
        response = await client.get(
            "/v1/auth/me",
            headers={"Authorization": f"Bearer {session['refresh_token']}"},
        )
        assert response.status_code == 401

    async def test_rejects_a_malformed_token(self, client: AsyncClient) -> None:
        response = await client.get("/v1/auth/me", headers={"Authorization": "Bearer nonsense"})
        assert response.status_code == 401


class TestLogout:
    async def test_ends_this_session_only(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        session = await register(client, platform="android")
        other = await second_device.post(
            "/v1/auth/login",
            json={
                "email": "abhilash@example.com",
                "password": DEFAULT_PASSWORD,
                "platform": "android",
            },
        )
        other_refresh = other.json()["refresh_token"]

        response = await client.post(
            "/v1/auth/logout",
            json={"refresh_token": session["refresh_token"]},
            headers=auth_headers(session),
        )
        assert response.status_code == 204

        # This device is out...
        dead = await client.post(
            "/v1/auth/refresh",
            json={"refresh_token": session["refresh_token"], "platform": "android"},
        )
        assert dead.status_code == 401

        # ...the other is not.
        alive = await second_device.post(
            "/v1/auth/refresh",
            json={"refresh_token": other_refresh, "platform": "android"},
        )
        assert alive.status_code == 200

    async def test_all_sessions_signs_out_everywhere(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        session = await register(client, platform="android")
        other = await second_device.post(
            "/v1/auth/login",
            json={
                "email": "abhilash@example.com",
                "password": DEFAULT_PASSWORD,
                "platform": "android",
            },
        )

        await client.post(
            "/v1/auth/logout",
            json={"all_sessions": True},
            headers=auth_headers(session),
        )

        dead = await second_device.post(
            "/v1/auth/refresh",
            json={
                "refresh_token": other.json()["refresh_token"],
                "platform": "android",
            },
        )
        assert dead.status_code == 401


class TestRateLimiting:
    async def test_repeated_failures_are_throttled(self, client: AsyncClient) -> None:
        await register(client)
        statuses = []
        for _ in range(12):
            response = await client.post(
                "/v1/auth/login",
                json={"email": "abhilash@example.com", "password": "wrong-passphrase"},
            )
            statuses.append(response.status_code)

        assert 429 in statuses, "credential stuffing should be bounded"
        # The limit is 10, so the first ten attempts get a normal rejection.
        assert statuses[:10] == [401] * 10

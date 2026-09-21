"""Profiles, avatars and preferred language."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, register

pytestmark = pytest.mark.integration


class TestOwnProfile:
    async def test_returns_the_signed_in_profile(self, client: AsyncClient) -> None:
        session = await register(client)
        response = await client.get("/v1/users/me", headers=auth_headers(session))
        body = response.json()

        assert response.status_code == 200
        assert body["display_name"] == "Abhilash"
        assert body["email"] == "abhilash@example.com"
        # A registration that names no role now lands on `employee` rather
        # than the pre-roles `user` default: every new account should have a
        # real place in the organisation, and `user` survives only as the
        # reading for rows that predate roles entirely.
        assert body["platform_role"] == "employee"

    async def test_requires_authentication(self, client: AsyncClient) -> None:
        assert (await client.get("/v1/users/me")).status_code == 401


class TestEditing:
    async def test_updates_display_name_and_status(self, client: AsyncClient) -> None:
        session = await register(client)
        response = await client.patch(
            "/v1/users/me",
            json={"display_name": "Abhilash Reddy", "status_text": "Shipping P1"},
            headers=auth_headers(session),
        )
        body = response.json()

        assert response.status_code == 200
        assert body["display_name"] == "Abhilash Reddy"
        assert body["status_text"] == "Shipping P1"

    async def test_a_partial_patch_leaves_other_fields_alone(self, client: AsyncClient) -> None:
        """Setting only the language must not blank the status text."""
        session = await register(client)
        headers = auth_headers(session)

        await client.patch("/v1/users/me", json={"status_text": "Do not erase me"}, headers=headers)
        response = await client.patch(
            "/v1/users/me", json={"preferred_language": "te-IN"}, headers=headers
        )

        assert response.json()["status_text"] == "Do not erase me"
        assert response.json()["preferred_language"] == "te-IN"

    async def test_renaming_keeps_the_new_name_searchable(self, client: AsyncClient) -> None:
        """The resolver searches name_variants, so a rename must land there."""
        session = await register(client, display_name="Uday")
        response = await client.patch(
            "/v1/users/me",
            json={"display_name": "Uday Kumar"},
            headers=auth_headers(session),
        )
        variants = response.json()["name_variants"]

        assert variants[0] == "Uday Kumar"
        assert "Uday" not in variants, "the stale name should not linger"

    async def test_custom_variants_keep_the_display_name(self, client: AsyncClient) -> None:
        session = await register(client, display_name="Abhilash")
        response = await client.patch(
            "/v1/users/me",
            json={"name_variants": ["Abhi", "అభిలాష్"]},
            headers=auth_headers(session),
        )
        variants = response.json()["name_variants"]

        assert "Abhilash" in variants
        assert "Abhi" in variants
        assert "అభిలాష్" in variants

    async def test_deduplicates_and_trims_variants(self, client: AsyncClient) -> None:
        session = await register(client)
        response = await client.patch(
            "/v1/users/me",
            json={"name_variants": ["  Abhi  ", "Abhi", "", "   "]},
            headers=auth_headers(session),
        )
        assert response.json()["name_variants"].count("Abhi") == 1

    async def test_rejects_an_unsupported_language(self, client: AsyncClient) -> None:
        session = await register(client)
        response = await client.patch(
            "/v1/users/me",
            json={"preferred_language": "fr-FR"},
            headers=auth_headers(session),
        )
        assert response.status_code == 422
        assert "not supported yet" in response.json()["message"]

    async def test_rejects_a_blank_display_name(self, client: AsyncClient) -> None:
        session = await register(client)
        response = await client.patch(
            "/v1/users/me", json={"display_name": "   "}, headers=auth_headers(session)
        )
        assert response.status_code == 422

    async def test_rejects_unknown_fields(self, client: AsyncClient) -> None:
        """extra='forbid' keeps the generated TypeScript honest."""
        session = await register(client)
        response = await client.patch(
            "/v1/users/me",
            json={"platform_role": "super_admin"},
            headers=auth_headers(session),
        )
        assert response.status_code == 422


class TestAvatars:
    async def test_issues_an_upload_ticket(self, client: AsyncClient) -> None:
        session = await register(client)
        response = await client.post(
            "/v1/users/me/avatar",
            json={"mime_type": "image/png", "size_bytes": 120_000},
            headers=auth_headers(session),
        )
        body = response.json()

        assert response.status_code == 201
        assert body["storage_key"].startswith(f"avatars/{session['user']['id']}/")
        assert body["storage_key"].endswith(".png")
        assert body["upload_url"]

    async def test_rejects_a_disallowed_type(self, client: AsyncClient) -> None:
        session = await register(client)
        response = await client.post(
            "/v1/users/me/avatar",
            json={"mime_type": "application/pdf", "size_bytes": 1000},
            headers=auth_headers(session),
        )
        assert response.status_code == 422

    async def test_rejects_an_oversized_file(self, client: AsyncClient) -> None:
        session = await register(client)
        response = await client.post(
            "/v1/users/me/avatar",
            json={"mime_type": "image/png", "size_bytes": 50 * 1024 * 1024},
            headers=auth_headers(session),
        )
        assert response.status_code == 422

    async def test_confirming_sets_the_avatar(self, client: AsyncClient) -> None:
        session = await register(client)
        headers = auth_headers(session)
        ticket = await client.post(
            "/v1/users/me/avatar",
            json={"mime_type": "image/webp", "size_bytes": 4000},
            headers=headers,
        )
        response = await client.put(
            "/v1/users/me/avatar",
            json={"storage_key": ticket.json()["storage_key"]},
            headers=headers,
        )

        assert response.status_code == 200
        assert ticket.json()["storage_key"] in response.json()["avatar_url"]

    @pytest.mark.parametrize(
        "storage_key",
        [
            "avatars/someone-else/evil.png",
            "avatars/../../secrets/key.png",
            "messages/private-attachment.png",
        ],
        ids=["another user", "traversal", "unrelated prefix"],
    )
    async def test_cannot_claim_someone_elses_object(
        self, client: AsyncClient, storage_key: str
    ) -> None:
        """The client names the key it uploaded, so the key must be one we
        would have issued to this account."""
        session = await register(client)
        response = await client.put(
            "/v1/users/me/avatar",
            json={"storage_key": storage_key},
            headers=auth_headers(session),
        )
        assert response.status_code == 403


class TestPublicProfile:
    async def test_hides_the_email(self, client: AsyncClient, second_device: AsyncClient) -> None:
        """An email is a sign-in identifier, not something group members read."""
        subject = await register(client, email="uday@example.com", display_name="Uday")
        viewer = await register(
            second_device, email="abhilash@example.com", display_name="Abhilash"
        )

        response = await second_device.get(
            f"/v1/users/{subject['user']['id']}", headers=auth_headers(viewer)
        )
        body = response.json()

        assert response.status_code == 200
        assert body["display_name"] == "Uday"
        assert "email" not in body
        assert "name_variants" not in body

    async def test_requires_authentication(self, client: AsyncClient) -> None:
        session = await register(client)
        response = await client.get(f"/v1/users/{session['user']['id']}")
        assert response.status_code == 401

    async def test_unknown_user_is_a_404(self, client: AsyncClient) -> None:
        session = await register(client)
        response = await client.get(
            "/v1/users/01J000000000000000000000ZZ", headers=auth_headers(session)
        )
        assert response.status_code == 404

"""Administration: who may manage whom, and what they can see while doing it.

The tests that matter most here are the refusals. An admin dashboard that
lists users is easy to get right and easy to test; what is worth pinning is
everything it must *not* permit — a normal user reaching the surface at all,
anybody editing their own role, an admin minting a super-admin, and the
dashboard handing over message contents along with the membership list.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import DEFAULT_PASSWORD, auth_headers, register
from toktok.core.permissions import PlatformRole
from toktok.db.models import User
from toktok.db.session import session_scope

pytestmark = pytest.mark.integration


async def make_admin(email: str, *, role: PlatformRole = PlatformRole.ADMIN) -> None:
    """Promote out of band, exactly as the bootstrap command does.

    There is deliberately no HTTP route that can do this, which is why the
    tests cannot either.
    """
    async with session_scope() as db:
        user = await db.scalar(select(User).where(User.email == email))
        assert user is not None
        user.platform_role = role.value


async def admin_session(
    client: AsyncClient, *, email: str = "boss@example.com", role: PlatformRole = PlatformRole.ADMIN
) -> dict[str, str]:
    await register(client, email=email, display_name="Boss")
    await make_admin(email, role=role)
    signed_in = await client.post(
        "/v1/auth/login",
        json={"email": email, "password": DEFAULT_PASSWORD, "platform": "web"},
    )
    assert signed_in.status_code == 200, signed_in.text
    return auth_headers(signed_in.json())


class TestRegistrationRoles:
    @pytest.mark.parametrize("role", ["admin", "super_admin"])
    async def test_a_privileged_role_cannot_be_chosen_when_signing_up(
        self, client: AsyncClient, role: str
    ) -> None:
        """The dropdown is not what stops this.

        Anyone can POST whatever body they like, so the refusal lives in the
        schema and is checked here against a crafted request rather than
        against the form.
        """
        response = await client.post(
            "/v1/auth/register",
            json={
                "email": "sneaky@example.com",
                "password": DEFAULT_PASSWORD,
                "display_name": "Sneaky",
                "role": role,
                "platform": "web",
            },
        )
        assert response.status_code == 422

    @pytest.mark.parametrize("role", ["developer", "employee", "hr", "manager"])
    async def test_employee_roles_are_allowed(self, client: AsyncClient, role: str) -> None:
        response = await client.post(
            "/v1/auth/register",
            json={
                "email": f"{role}@example.com",
                "password": DEFAULT_PASSWORD,
                "display_name": role.title(),
                "role": role,
                "department": "Platform",
                "platform": "web",
            },
        )
        assert response.status_code == 201, response.text
        assert response.json()["user"]["platform_role"] == role

    async def test_identity_fields_are_stored_and_returned(self, client: AsyncClient) -> None:
        response = await client.post(
            "/v1/auth/register",
            json={
                "email": "full@example.com",
                "password": DEFAULT_PASSWORD,
                "display_name": "Full Record",
                "phone": "+91 98765 43210",
                "role": "hr",
                "department": "People",
                "platform": "web",
            },
        )
        assert response.status_code == 201, response.text
        user = response.json()["user"]
        assert user["department"] == "People"
        # Stored bare: two spellings of one number must collide on the unique
        # index rather than becoming two accounts.
        assert user["phone"] == "+919876543210"

    async def test_a_phone_number_cannot_be_registered_twice(self, client: AsyncClient) -> None:
        body: dict[str, Any] = {
            "password": DEFAULT_PASSWORD,
            "display_name": "One",
            "phone": "+919876500000",
            "platform": "web",
        }
        first = await client.post("/v1/auth/register", json={**body, "email": "one@example.com"})
        assert first.status_code == 201
        second = await client.post("/v1/auth/register", json={**body, "email": "two@example.com"})
        assert second.status_code == 409


class TestTheAdminSurfaceIsClosed:
    """A normal user must not be able to tell the dashboard is even there."""

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("get", "/v1/admin/stats"),
            ("get", "/v1/admin/users"),
            ("get", "/v1/admin/groups"),
            ("get", "/v1/admin/roles"),
        ],
    )
    async def test_every_read_is_refused(self, client: AsyncClient, method: str, path: str) -> None:
        session = await register(client)
        response = await getattr(client, method)(path, headers=auth_headers(session))
        # 404, not 403: whether an admin surface exists is not something an
        # ordinary account gets to learn.
        assert response.status_code == 404

    async def test_every_write_is_refused(self, client: AsyncClient) -> None:
        session = await register(client)
        headers = auth_headers(session)
        user_id = session["user"]["id"]

        assert (
            await client.patch(
                f"/v1/admin/users/{user_id}", headers=headers, json={"department": "Hacked"}
            )
        ).status_code == 404
        assert (
            await client.post(
                "/v1/admin/groups", headers=headers, json={"title": "Nope", "member_ids": []}
            )
        ).status_code == 404

    async def test_an_unauthenticated_caller_gets_nothing(self, client: AsyncClient) -> None:
        assert (await client.get("/v1/admin/users")).status_code == 401

    async def test_a_deactivated_admin_loses_the_surface_immediately(
        self, client: AsyncClient
    ) -> None:
        """The role is read from the database per request, not from the token.

        An account switched off at 10:00 must stop working at 10:00, not
        whenever its access token happens to expire.
        """
        headers = await admin_session(client)
        assert (await client.get("/v1/admin/stats", headers=headers)).status_code == 200

        async with session_scope() as db:
            user = await db.scalar(select(User).where(User.email == "boss@example.com"))
            assert user is not None
            user.is_active = False

        assert (await client.get("/v1/admin/stats", headers=headers)).status_code == 401


class TestNobodyPromotesThemselves:
    async def test_a_normal_user_cannot_raise_their_own_role(self, client: AsyncClient) -> None:
        session = await register(client)
        headers = auth_headers(session)
        user_id = session["user"]["id"]

        assert (
            await client.patch(
                f"/v1/admin/users/{user_id}", headers=headers, json={"role": "admin"}
            )
        ).status_code == 404
        # And the ordinary profile endpoint has no role field to abuse.
        assert (
            await client.patch("/v1/users/me", headers=headers, json={"platform_role": "admin"})
        ).status_code == 422

        after = await client.get("/v1/users/me", headers=headers)
        assert after.json()["platform_role"] != "admin"

    async def test_an_admin_cannot_edit_their_own_role(self, client: AsyncClient) -> None:
        """Not to promote, and not to demote.

        Promotion is the attack. Demotion is the accident that locks the last
        administrator out of the dashboard.
        """
        headers = await admin_session(client)
        me = await client.get("/v1/users/me", headers=headers)
        my_id = me.json()["id"]

        response = await client.patch(
            f"/v1/admin/users/{my_id}", headers=headers, json={"role": "super_admin"}
        )
        assert response.status_code == 403

    async def test_an_admin_cannot_grant_a_role_above_their_own(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        headers = await admin_session(client)
        other = await register(second_device, email="other@example.com", display_name="Other")

        response = await client.patch(
            f"/v1/admin/users/{other['user']['id']}",
            headers=headers,
            json={"role": "super_admin"},
        )
        assert response.status_code == 403

    async def test_a_super_admin_may_grant_super_admin(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        headers = await admin_session(client, role=PlatformRole.SUPER_ADMIN)
        other = await register(second_device, email="other@example.com", display_name="Other")

        response = await client.patch(
            f"/v1/admin/users/{other['user']['id']}",
            headers=headers,
            json={"role": "super_admin"},
        )
        assert response.status_code == 200
        assert response.json()["role"] == "super_admin"

    async def test_the_last_administrator_cannot_be_demoted(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Otherwise the dashboard becomes unreachable by anyone, forever."""
        headers = await admin_session(client, role=PlatformRole.SUPER_ADMIN)
        other = await register(second_device, email="other@example.com", display_name="Other")
        promoted = await client.patch(
            f"/v1/admin/users/{other['user']['id']}", headers=headers, json={"role": "admin"}
        )
        assert promoted.status_code == 200

        # Two admins now, so demoting one is fine.
        demoted = await client.patch(
            f"/v1/admin/users/{other['user']['id']}", headers=headers, json={"role": "employee"}
        )
        assert demoted.status_code == 200

        # One left. Deactivating them is refused for the same reason.
        me = await client.get("/v1/users/me", headers=headers)
        assert (
            await client.patch(
                f"/v1/admin/users/{me.json()['id']}", headers=headers, json={"is_active": False}
            )
        ).status_code == 403


class TestManagingPeople:
    async def test_search_finds_a_user_by_every_handle(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        headers = await admin_session(client)
        await second_device.post(
            "/v1/auth/register",
            json={
                "email": "priya@example.com",
                "password": DEFAULT_PASSWORD,
                "display_name": "Priya Sharma",
                "phone": "+919812345678",
                "role": "developer",
                "department": "Design",
                "platform": "web",
            },
        )

        for query in ("Priya", "priya@example.com", "9812345678", "Design"):
            found = await client.get("/v1/admin/users", headers=headers, params={"search": query})
            names = [u["display_name"] for u in found.json()["users"]]
            assert "Priya Sharma" in names, f"search {query!r} found {names}"

    async def test_filters_narrow_the_list(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        headers = await admin_session(client)
        await second_device.post(
            "/v1/auth/register",
            json={
                "email": "dev@example.com",
                "password": DEFAULT_PASSWORD,
                "display_name": "Dev Person",
                "role": "developer",
                "department": "Engineering",
                "platform": "web",
            },
        )

        by_role = await client.get("/v1/admin/users", headers=headers, params={"role": "developer"})
        assert [u["display_name"] for u in by_role.json()["users"]] == ["Dev Person"]

        by_dept = await client.get(
            "/v1/admin/users", headers=headers, params={"department": "Engineering"}
        )
        assert [u["display_name"] for u in by_dept.json()["users"]] == ["Dev Person"]

    async def test_editing_details_role_and_department(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        headers = await admin_session(client)
        other = await register(second_device, email="other@example.com", display_name="Other")

        response = await client.patch(
            f"/v1/admin/users/{other['user']['id']}",
            headers=headers,
            json={
                "display_name": "Renamed Person",
                "role": "manager",
                "department": "Operations",
                "phone": "+919800000001",
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["display_name"] == "Renamed Person"
        assert body["role"] == "manager"
        assert body["department"] == "Operations"

    async def test_renaming_keeps_the_voice_resolver_in_step(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The name the resolver searches must follow the name on screen.

        Otherwise saying the new name would not reach them, and only the old
        one would — which reads as voice routing being broken.
        """
        headers = await admin_session(client)
        other = await register(second_device, email="other@example.com", display_name="Old Name")

        await client.patch(
            f"/v1/admin/users/{other['user']['id']}",
            headers=headers,
            json={"display_name": "New Name"},
        )

        async with session_scope() as db:
            from toktok.db.models import Profile

            profile = await db.scalar(select(Profile).where(Profile.user_id == other["user"]["id"]))
            assert profile is not None
            assert "New Name" in profile.name_variants

    async def test_deactivating_an_account_stops_it_working(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        headers = await admin_session(client)
        other = await register(second_device, email="other@example.com", display_name="Other")

        response = await client.patch(
            f"/v1/admin/users/{other['user']['id']}", headers=headers, json={"is_active": False}
        )
        assert response.status_code == 200
        assert response.json()["is_active"] is False

        refused = await second_device.post(
            "/v1/auth/login",
            json={"email": "other@example.com", "password": DEFAULT_PASSWORD, "platform": "web"},
        )
        assert refused.status_code == 401


class TestManagingGroups:
    async def test_a_group_an_admin_creates_is_an_ordinary_group(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The point of reusing GroupService rather than writing a new one.

        The member did not ask for this group and was not online when it was
        made; it still has to be in their chat list, because it is a real
        conversation and not an admin-only record.
        """
        headers = await admin_session(client)
        member = await register(second_device, email="member@example.com", display_name="Member")

        created = await client.post(
            "/v1/admin/groups",
            headers=headers,
            json={
                "title": "Engineering",
                "description": "Everyone who ships",
                "member_ids": [member["user"]["id"]],
            },
        )
        assert created.status_code == 201, created.text
        group_id = created.json()["id"]
        assert created.json()["description"] == "Everyone who ships"

        listed = await second_device.get("/v1/conversations", headers=auth_headers(member))
        assert group_id in [c["id"] for c in listed.json()["conversations"]]

    async def test_members_can_be_added_and_removed(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        headers = await admin_session(client)
        member = await register(second_device, email="member@example.com", display_name="Member")

        created = await client.post(
            "/v1/admin/groups", headers=headers, json={"title": "HR", "member_ids": []}
        )
        group_id = created.json()["id"]

        added = await client.post(
            f"/v1/admin/groups/{group_id}/members",
            headers=headers,
            json={"user_ids": [member["user"]["id"]]},
        )
        assert added.status_code == 200
        assert member["user"]["id"] in [m["user_id"] for m in added.json()["members"]]

        in_chat = await second_device.get("/v1/conversations", headers=auth_headers(member))
        assert group_id in [c["id"] for c in in_chat.json()["conversations"]]

        removed = await client.delete(
            f"/v1/admin/groups/{group_id}/members/{member['user']['id']}", headers=headers
        )
        assert removed.status_code == 200
        assert member["user"]["id"] not in [m["user_id"] for m in removed.json()["members"]]

        gone = await second_device.get("/v1/conversations", headers=auth_headers(member))
        assert group_id not in [c["id"] for c in gone.json()["conversations"]]

    async def test_group_information_can_be_edited(self, client: AsyncClient) -> None:
        headers = await admin_session(client)
        created = await client.post(
            "/v1/admin/groups", headers=headers, json={"title": "Marketing", "member_ids": []}
        )
        group_id = created.json()["id"]

        updated = await client.patch(
            f"/v1/admin/groups/{group_id}",
            headers=headers,
            json={"title": "Growth", "description": "Renamed"},
        )
        assert updated.status_code == 200
        assert updated.json()["title"] == "Growth"
        assert updated.json()["description"] == "Renamed"

    async def test_a_group_can_be_archived(self, client: AsyncClient) -> None:
        headers = await admin_session(client)
        created = await client.post(
            "/v1/admin/groups", headers=headers, json={"title": "Temporary", "member_ids": []}
        )
        group_id = created.json()["id"]

        assert (
            await client.delete(f"/v1/admin/groups/{group_id}", headers=headers)
        ).status_code == 204
        assert (
            await client.get(f"/v1/admin/groups/{group_id}", headers=headers)
        ).status_code == 404

    async def test_the_group_view_carries_no_message_contents(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Managing a room is not permission to read it.

        The member sends a message; the admin's view of the group must show
        that they are in it and nothing about what they said.
        """
        headers = await admin_session(client)
        member = await register(second_device, email="member@example.com", display_name="Member")
        created = await client.post(
            "/v1/admin/groups",
            headers=headers,
            json={"title": "Private", "member_ids": [member["user"]["id"]]},
        )
        group_id = created.json()["id"]

        await second_device.post(
            f"/v1/conversations/{group_id}/messages",
            headers=auth_headers(member),
            json={"body": "a private and secret sentence"},
        )

        seen = await client.get(f"/v1/admin/groups/{group_id}", headers=headers)
        assert seen.status_code == 200
        assert "a private and secret sentence" not in seen.text
        assert "messages" not in seen.json()


class TestStatistics:
    async def test_the_dashboard_numbers_add_up(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        headers = await admin_session(client)
        await register(second_device, email="one@example.com", display_name="One")

        stats = await client.get("/v1/admin/stats", headers=headers)
        assert stats.status_code == 200
        body = stats.json()
        assert body["total_users"] >= 2
        assert body["active_users"] + body["inactive_users"] == body["total_users"]
        assert body["admins"] >= 1
        assert isinstance(body["by_role"], dict)

    async def test_roles_are_served_rather_than_hardcoded_in_the_client(
        self, client: AsyncClient
    ) -> None:
        headers = await admin_session(client)
        roles = await client.get("/v1/admin/roles", headers=headers)
        assert roles.status_code == 200
        assert "admin" in roles.json()["assignable"]
        # Public registration is offered the employee roles only.
        assert "admin" not in roles.json()["employee"]

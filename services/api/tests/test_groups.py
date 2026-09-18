"""Groups: roles, membership, invites and system messages."""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import update

from tests.conftest import auth_headers, register, send
from toktok.db.models import ConversationInvite
from toktok.db.session import session_scope

pytestmark = pytest.mark.integration


async def person(client: AsyncClient, name: str) -> dict[str, Any]:
    return await register(
        client,
        email=f"{name.lower()}@example.com",
        display_name=name,
        password="a-fine-passphrase-here",
    )


async def make_group(
    client: AsyncClient, owner: dict[str, Any], title: str, member_ids: list[str]
) -> dict[str, Any]:
    response = await client.post(
        "/v1/groups",
        json={"title": title, "member_ids": member_ids},
        headers=auth_headers(owner),
    )
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


async def five_people(client: AsyncClient) -> list[dict[str, Any]]:
    """Abhilash owns; the rest are members."""
    return [await person(client, name) for name in ("Abhilash", "Uday", "Priya", "Ravi", "Meera")]


def system_events(messages: list[dict[str, Any]]) -> list[str]:
    return [m["meta"]["event"] for m in messages if m["type"] == "system"]


class TestCreation:
    async def test_creates_a_group_with_the_creator_as_owner(self, client: AsyncClient) -> None:
        people = await five_people(client)
        owner, *rest = people

        group = await make_group(client, owner, "Developers", [p["user"]["id"] for p in rest])

        assert group["type"] == "group"
        assert group["title"] == "Developers"
        assert len(group["members"]) == 5

        roles = {m["user_id"]: m["role"] for m in group["members"]}
        assert roles[owner["user"]["id"]] == "owner"
        assert all(roles[p["user"]["id"]] == "member" for p in rest)

    async def test_records_its_own_creation_in_the_timeline(self, client: AsyncClient) -> None:
        people = await five_people(client)
        owner, *rest = people
        group = await make_group(client, owner, "Developers", [p["user"]["id"] for p in rest])

        history = await client.get(
            f"/v1/conversations/{group['id']}/messages", headers=auth_headers(owner)
        )
        assert system_events(history.json()["messages"]) == [
            "group_created",
            "members_added",
        ]

    async def test_system_messages_carry_structure_not_english(self, client: AsyncClient) -> None:
        """A rendered sentence could not be shown in the reader's language."""
        people = await five_people(client)
        owner, uday, *_ = people
        group = await make_group(client, owner, "Developers", [uday["user"]["id"]])

        history = await client.get(
            f"/v1/conversations/{group['id']}/messages", headers=auth_headers(owner)
        )
        added = next(
            m for m in history.json()["messages"] if m["meta"].get("event") == "members_added"
        )
        assert added["body"] is None, "no baked-in prose"
        assert added["meta"]["actor_id"] == owner["user"]["id"]
        assert added["meta"]["target_ids"] == [uday["user"]["id"]]

    async def test_rejects_a_blank_name(self, client: AsyncClient) -> None:
        owner = await person(client, "Abhilash")
        response = await client.post(
            "/v1/groups", json={"title": "   "}, headers=auth_headers(owner)
        )
        assert response.status_code == 422

    async def test_rejects_an_unknown_member(self, client: AsyncClient) -> None:
        owner = await person(client, "Abhilash")
        response = await client.post(
            "/v1/groups",
            json={"title": "Ghosts", "member_ids": ["01J000000000000000000000ZZ"]},
            headers=auth_headers(owner),
        )
        assert response.status_code == 404


class TestConversing:
    async def test_five_people_converse_and_all_see_everything(self, client: AsyncClient) -> None:
        """P3's exit criterion."""
        people = await five_people(client)
        owner, *rest = people
        group = await make_group(client, owner, "Developers", [p["user"]["id"] for p in rest])

        for index, speaker in enumerate(people):
            response = await send(client, speaker, group["id"], f"message from {index}")
            assert response.status_code == 201

        for viewer in people:
            history = await client.get(
                f"/v1/conversations/{group['id']}/messages",
                params={"limit": 100},
                headers=auth_headers(viewer),
            )
            texts = [m["body"] for m in history.json()["messages"] if m["type"] == "text"]
            assert len(texts) == 5, f"{viewer['user']['display_name']} is missing messages"

    async def test_unread_counts_are_per_person(self, client: AsyncClient) -> None:
        people = await five_people(client)
        owner, uday, *_ = people
        group = await make_group(client, owner, "Developers", [p["user"]["id"] for p in people[1:]])

        await send(client, owner, group["id"], "standup at ten")

        for viewer, expects_unread in ((owner, False), (uday, True)):
            listing = await client.get("/v1/conversations", headers=auth_headers(viewer))
            group_row = next(c for c in listing.json()["conversations"] if c["id"] == group["id"])
            assert (group_row["unread_count"] > 0) is expects_unread


class TestRoles:
    async def test_a_member_cannot_rename_or_add(self, client: AsyncClient) -> None:
        people = await five_people(client)
        owner, uday, priya, *_ = people
        group = await make_group(client, owner, "Developers", [uday["user"]["id"]])

        renamed = await client.patch(
            f"/v1/groups/{group['id']}",
            json={"title": "Hijacked"},
            headers=auth_headers(uday),
        )
        added = await client.post(
            f"/v1/groups/{group['id']}/members",
            json={"member_ids": [priya["user"]["id"]]},
            headers=auth_headers(uday),
        )
        assert renamed.status_code == 403
        assert added.status_code == 403

    async def test_owner_promotes_and_the_admin_can_then_manage(self, client: AsyncClient) -> None:
        people = await five_people(client)
        owner, uday, priya, *_ = people
        group = await make_group(client, owner, "Developers", [uday["user"]["id"]])

        promoted = await client.patch(
            f"/v1/groups/{group['id']}/members/{uday['user']['id']}",
            json={"role": "admin"},
            headers=auth_headers(owner),
        )
        assert promoted.status_code == 200

        added = await client.post(
            f"/v1/groups/{group['id']}/members",
            json={"member_ids": [priya["user"]["id"]]},
            headers=auth_headers(uday),
        )
        assert added.status_code == 200

    async def test_an_admin_cannot_remove_a_peer_or_the_owner(self, client: AsyncClient) -> None:
        """Equal rank is refused on purpose.

        Two admins who can each remove the other turn a disagreement into a
        race, and an admin removing the owner would leave the group with
        nobody able to manage it.
        """
        people = await five_people(client)
        owner, uday, priya, *_ = people
        group = await make_group(
            client, owner, "Developers", [uday["user"]["id"], priya["user"]["id"]]
        )

        for target in (uday, priya):
            await client.patch(
                f"/v1/groups/{group['id']}/members/{target['user']['id']}",
                json={"role": "admin"},
                headers=auth_headers(owner),
            )

        removed_peer = await client.delete(
            f"/v1/groups/{group['id']}/members/{priya['user']['id']}",
            headers=auth_headers(uday),
        )
        removed_owner = await client.delete(
            f"/v1/groups/{group['id']}/members/{owner['user']['id']}",
            headers=auth_headers(uday),
        )
        assert removed_peer.status_code == 403
        assert removed_owner.status_code == 403

    async def test_an_admin_can_remove_an_ordinary_member(self, client: AsyncClient) -> None:
        people = await five_people(client)
        owner, uday, priya, *_ = people
        group = await make_group(
            client, owner, "Developers", [uday["user"]["id"], priya["user"]["id"]]
        )
        await client.patch(
            f"/v1/groups/{group['id']}/members/{uday['user']['id']}",
            json={"role": "admin"},
            headers=auth_headers(owner),
        )

        response = await client.delete(
            f"/v1/groups/{group['id']}/members/{priya['user']['id']}",
            headers=auth_headers(uday),
        )
        assert response.status_code == 204

        gone = await client.get(f"/v1/conversations/{group['id']}", headers=auth_headers(priya))
        assert gone.status_code == 404

    async def test_only_the_owner_changes_roles(self, client: AsyncClient) -> None:
        people = await five_people(client)
        owner, uday, priya, *_ = people
        group = await make_group(
            client, owner, "Developers", [uday["user"]["id"], priya["user"]["id"]]
        )
        await client.patch(
            f"/v1/groups/{group['id']}/members/{uday['user']['id']}",
            json={"role": "admin"},
            headers=auth_headers(owner),
        )

        response = await client.patch(
            f"/v1/groups/{group['id']}/members/{priya['user']['id']}",
            json={"role": "admin"},
            headers=auth_headers(uday),
        )
        assert response.status_code == 403

    async def test_the_owner_cannot_demote_themselves(self, client: AsyncClient) -> None:
        """That is a transfer, which is a separate deliberate action."""
        people = await five_people(client)
        owner, uday, *_ = people
        group = await make_group(client, owner, "Developers", [uday["user"]["id"]])

        response = await client.patch(
            f"/v1/groups/{group['id']}/members/{owner['user']['id']}",
            json={"role": "member"},
            headers=auth_headers(owner),
        )
        assert response.status_code == 403

    async def test_role_cannot_be_set_to_owner_by_assignment(self, client: AsyncClient) -> None:
        people = await five_people(client)
        owner, uday, *_ = people
        group = await make_group(client, owner, "Developers", [uday["user"]["id"]])

        response = await client.patch(
            f"/v1/groups/{group['id']}/members/{uday['user']['id']}",
            json={"role": "owner"},
            headers=auth_headers(owner),
        )
        assert response.status_code == 403


class TestLeaving:
    async def test_anyone_can_leave(self, client: AsyncClient) -> None:
        people = await five_people(client)
        owner, uday, *_ = people
        group = await make_group(client, owner, "Developers", [uday["user"]["id"]])

        response = await client.delete(
            f"/v1/groups/{group['id']}/members/{uday['user']['id']}",
            headers=auth_headers(uday),
        )
        assert response.status_code == 204

        gone = await client.get(f"/v1/conversations/{group['id']}", headers=auth_headers(uday))
        assert gone.status_code == 404

    async def test_ownership_passes_when_the_owner_leaves(self, client: AsyncClient) -> None:
        """A group whose owner walks away must not become unmanageable."""
        people = await five_people(client)
        owner, uday, priya, *_ = people
        group = await make_group(
            client, owner, "Developers", [uday["user"]["id"], priya["user"]["id"]]
        )
        await client.patch(
            f"/v1/groups/{group['id']}/members/{priya['user']['id']}",
            json={"role": "admin"},
            headers=auth_headers(owner),
        )

        await client.delete(
            f"/v1/groups/{group['id']}/members/{owner['user']['id']}",
            headers=auth_headers(owner),
        )

        after = await client.get(f"/v1/conversations/{group['id']}", headers=auth_headers(priya))
        roles = {m["user_id"]: m["role"] for m in after.json()["members"]}
        # The admin inherits ahead of the ordinary member.
        assert roles[priya["user"]["id"]] == "owner"
        assert roles[uday["user"]["id"]] == "member"

    async def test_the_remaining_member_inherits_when_there_is_no_admin(
        self, client: AsyncClient
    ) -> None:
        people = await five_people(client)
        owner, uday, *_ = people
        group = await make_group(client, owner, "Developers", [uday["user"]["id"]])

        await client.delete(
            f"/v1/groups/{group['id']}/members/{owner['user']['id']}",
            headers=auth_headers(owner),
        )

        after = await client.get(f"/v1/conversations/{group['id']}", headers=auth_headers(uday))
        roles = {m["user_id"]: m["role"] for m in after.json()["members"]}
        assert roles[uday["user"]["id"]] == "owner"


class TestTransfer:
    async def test_owner_hands_over_and_is_demoted(self, client: AsyncClient) -> None:
        people = await five_people(client)
        owner, uday, *_ = people
        group = await make_group(client, owner, "Developers", [uday["user"]["id"]])

        response = await client.post(
            f"/v1/groups/{group['id']}/transfer/{uday['user']['id']}",
            headers=auth_headers(owner),
        )
        roles = {m["user_id"]: m["role"] for m in response.json()["members"]}

        assert response.status_code == 200
        assert roles[uday["user"]["id"]] == "owner"
        # Never two owners, not even briefly.
        assert roles[owner["user"]["id"]] == "admin"
        assert list(roles.values()).count("owner") == 1

    async def test_a_non_owner_cannot_transfer(self, client: AsyncClient) -> None:
        people = await five_people(client)
        owner, uday, priya, *_ = people
        group = await make_group(
            client, owner, "Developers", [uday["user"]["id"], priya["user"]["id"]]
        )

        response = await client.post(
            f"/v1/groups/{group['id']}/transfer/{priya['user']['id']}",
            headers=auth_headers(uday),
        )
        assert response.status_code == 403


class TestInvites:
    async def test_join_by_link(self, client: AsyncClient) -> None:
        people = await five_people(client)
        owner, uday, *_ = people
        group = await make_group(client, owner, "Developers", [])

        invite = await client.post(
            f"/v1/groups/{group['id']}/invites",
            json={"expires_in_hours": 24},
            headers=auth_headers(owner),
        )
        assert invite.status_code == 201

        joined = await client.post(
            "/v1/groups/join",
            json={"code": invite.json()["code"]},
            headers=auth_headers(uday),
        )
        assert joined.status_code == 200
        assert uday["user"]["id"] in {m["user_id"] for m in joined.json()["members"]}

    async def test_members_cannot_create_invites(self, client: AsyncClient) -> None:
        people = await five_people(client)
        owner, uday, *_ = people
        group = await make_group(client, owner, "Developers", [uday["user"]["id"]])

        response = await client.post(
            f"/v1/groups/{group['id']}/invites", json={}, headers=auth_headers(uday)
        )
        assert response.status_code == 403

    async def test_a_revoked_link_stops_working(self, client: AsyncClient) -> None:
        people = await five_people(client)
        owner, uday, *_ = people
        group = await make_group(client, owner, "Developers", [])

        invite = await client.post(
            f"/v1/groups/{group['id']}/invites", json={}, headers=auth_headers(owner)
        )
        await client.delete(
            f"/v1/groups/invites/{invite.json()['id']}", headers=auth_headers(owner)
        )

        response = await client.post(
            "/v1/groups/join",
            json={"code": invite.json()["code"]},
            headers=auth_headers(uday),
        )
        assert response.status_code == 422

    async def test_an_expired_link_stops_working(self, client: AsyncClient) -> None:
        people = await five_people(client)
        owner, uday, *_ = people
        group = await make_group(client, owner, "Developers", [])

        invite = await client.post(
            f"/v1/groups/{group['id']}/invites",
            json={"expires_in_hours": 1},
            headers=auth_headers(owner),
        )
        async with session_scope() as db:
            await db.execute(
                update(ConversationInvite)
                .where(ConversationInvite.id == invite.json()["id"])
                .values(expires_at=dt.datetime.now(dt.UTC) - dt.timedelta(minutes=5))
            )

        response = await client.post(
            "/v1/groups/join",
            json={"code": invite.json()["code"]},
            headers=auth_headers(uday),
        )
        assert response.status_code == 422

    async def test_use_count_is_enforced(self, client: AsyncClient) -> None:
        people = await five_people(client)
        owner, uday, priya, *_ = people
        group = await make_group(client, owner, "Developers", [])

        invite = await client.post(
            f"/v1/groups/{group['id']}/invites",
            json={"max_uses": 1},
            headers=auth_headers(owner),
        )
        code = invite.json()["code"]

        first = await client.post(
            "/v1/groups/join", json={"code": code}, headers=auth_headers(uday)
        )
        second = await client.post(
            "/v1/groups/join", json={"code": code}, headers=auth_headers(priya)
        )
        assert first.status_code == 200
        assert second.status_code == 422

    async def test_an_unknown_code_looks_the_same_as_an_expired_one(
        self, client: AsyncClient
    ) -> None:
        """Otherwise the error itself confirms a group exists."""
        uday = await person(client, "Uday")
        response = await client.post(
            "/v1/groups/join", json={"code": "not-a-real-code"}, headers=auth_headers(uday)
        )
        assert response.status_code == 422
        assert response.json()["message"] == "That invite link is not valid any more."

    async def test_following_your_own_group_link_just_opens_it(self, client: AsyncClient) -> None:
        people = await five_people(client)
        owner, uday, *_ = people
        group = await make_group(client, owner, "Developers", [uday["user"]["id"]])

        invite = await client.post(
            f"/v1/groups/{group['id']}/invites", json={}, headers=auth_headers(owner)
        )
        response = await client.post(
            "/v1/groups/join",
            json={"code": invite.json()["code"]},
            headers=auth_headers(uday),
        )
        assert response.status_code == 200
        assert response.json()["id"] == group["id"]


class TestMuteAndDelete:
    async def test_muting_is_private_to_the_muter(self, client: AsyncClient) -> None:
        people = await five_people(client)
        owner, uday, *_ = people
        group = await make_group(client, owner, "Developers", [uday["user"]["id"]])
        until = (dt.datetime.now(dt.UTC) + dt.timedelta(hours=8)).isoformat()

        muted = await client.post(
            f"/v1/groups/{group['id']}/mute",
            json={"muted_until": until},
            headers=auth_headers(uday),
        )
        assert muted.status_code == 200
        assert muted.json()["muted_until"] is not None

        others_view = await client.get(
            f"/v1/conversations/{group['id']}", headers=auth_headers(owner)
        )
        assert others_view.json()["muted_until"] is None

    async def test_mute_rejects_a_time_in_the_past(self, client: AsyncClient) -> None:
        owner = await person(client, "Abhilash")
        group = await make_group(client, owner, "Developers", [])
        past = (dt.datetime.now(dt.UTC) - dt.timedelta(hours=1)).isoformat()

        response = await client.post(
            f"/v1/groups/{group['id']}/mute",
            json={"muted_until": past},
            headers=auth_headers(owner),
        )
        assert response.status_code == 422

    async def test_only_the_owner_deletes_the_group(self, client: AsyncClient) -> None:
        people = await five_people(client)
        owner, uday, *_ = people
        group = await make_group(client, owner, "Developers", [uday["user"]["id"]])

        refused = await client.delete(f"/v1/groups/{group['id']}", headers=auth_headers(uday))
        assert refused.status_code == 403

        deleted = await client.delete(f"/v1/groups/{group['id']}", headers=auth_headers(owner))
        assert deleted.status_code == 204

        gone = await client.get(f"/v1/conversations/{group['id']}", headers=auth_headers(owner))
        assert gone.status_code == 404


class TestGroupEndpointsRejectDirectConversations:
    async def test_cannot_rename_a_direct_chat(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash = await person(client, "Abhilash")
        uday = await person(second_device, "Uday")
        direct = await client.post(
            "/v1/conversations/direct",
            json={"user_id": uday["user"]["id"]},
            headers=auth_headers(abhilash),
        )

        response = await client.patch(
            f"/v1/groups/{direct.json()['id']}",
            json={"title": "Not a group"},
            headers=auth_headers(abhilash),
        )
        assert response.status_code == 422

"""Chat core: conversations, messages, sequencing and sync."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, open_direct, register, send
from toktok.core.ids import new_id

pytestmark = pytest.mark.integration


async def two_people(
    client: AsyncClient, second_device: AsyncClient
) -> tuple[dict[str, Any], dict[str, Any], str]:
    """Abhilash and Uday, with a direct conversation already open."""
    abhilash = await register(client, email="abhilash@example.com", display_name="Abhilash")
    uday = await register(second_device, email="uday@example.com", display_name="Uday")
    conversation = await open_direct(client, abhilash, uday["user"]["id"])
    return abhilash, uday, conversation["id"]


class TestOpeningDirect:
    async def test_creates_a_conversation_with_both_people(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, uday, conversation_id = await two_people(client, second_device)

        response = await client.get(
            f"/v1/conversations/{conversation_id}", headers=auth_headers(abhilash)
        )
        body = response.json()

        assert response.status_code == 200
        assert body["type"] == "direct"
        assert {m["user_id"] for m in body["members"]} == {
            abhilash["user"]["id"],
            uday["user"]["id"],
        }

    async def test_is_idempotent(self, client: AsyncClient, second_device: AsyncClient) -> None:
        abhilash, uday, first = await two_people(client, second_device)
        again = await open_direct(client, abhilash, uday["user"]["id"])
        assert again["id"] == first

    async def test_either_person_opens_the_same_conversation(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The key is order-independent, so (a,b) and (b,a) are one room."""
        abhilash, uday, from_abhilash = await two_people(client, second_device)
        from_uday = await open_direct(second_device, uday, abhilash["user"]["id"])
        assert from_uday["id"] == from_abhilash

    async def test_concurrent_opens_do_not_create_two_rooms(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Both tapping at once must not produce two conversations that
        then diverge — one holding half the messages."""
        abhilash = await register(client, email="abhilash@example.com")
        uday = await register(second_device, email="uday@example.com", display_name="Uday")

        results = await asyncio.gather(
            client.post(
                "/v1/conversations/direct",
                json={"user_id": uday["user"]["id"]},
                headers=auth_headers(abhilash),
            ),
            second_device.post(
                "/v1/conversations/direct",
                json={"user_id": abhilash["user"]["id"]},
                headers=auth_headers(uday),
            ),
        )
        ids = {r.json()["id"] for r in results}
        assert all(r.status_code == 200 for r in results)
        assert len(ids) == 1, "the unique direct_key should collapse these to one room"

    async def test_announces_the_new_conversation_to_both_members(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Sockets join their rooms at connect time.

        A conversation created afterwards has no room membership for anyone
        already online, so the server has to tell them to join. Without this
        the very first message to someone never reaches them live — it waits
        for their next reload, which is the failure a chat app cannot have.
        """
        emitted: list[tuple[str, dict[str, Any], str | None]] = []

        from toktok.main import sio

        original = sio.emit

        async def record(event: str, data: Any = None, **kwargs: Any) -> Any:
            emitted.append((event, data, kwargs.get("room")))
            return await original(event, data, **kwargs)

        sio.emit = record
        try:
            abhilash = await register(client, email="abhilash@example.com")
            uday = await register(second_device, email="uday@example.com", display_name="Uday")
            await open_direct(client, abhilash, uday["user"]["id"])
        finally:
            sio.emit = original

        announcements = [e for e in emitted if e[0] == "conversation:created"]
        rooms = {room for _, _, room in announcements}
        assert rooms == {
            f"user:{abhilash['user']['id']}",
            f"user:{uday['user']['id']}",
        }, "both members' devices must be told to join"

    async def test_rejects_a_conversation_with_yourself(self, client: AsyncClient) -> None:
        me = await register(client)
        response = await client.post(
            "/v1/conversations/direct",
            json={"user_id": me["user"]["id"]},
            headers=auth_headers(me),
        )
        assert response.status_code == 422

    async def test_unknown_person_is_a_404(self, client: AsyncClient) -> None:
        me = await register(client)
        response = await client.post(
            "/v1/conversations/direct",
            json={"user_id": "01J000000000000000000000ZZ"},
            headers=auth_headers(me),
        )
        assert response.status_code == 404


class TestSending:
    async def test_assigns_sequences_from_one(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _, conversation_id = await two_people(client, second_device)

        for expected in (1, 2, 3):
            response = await send(client, abhilash, conversation_id, f"message {expected}")
            assert response.status_code == 201
            assert response.json()["seq"] == expected

    async def test_send_is_idempotent_on_the_client_id(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """A retry after a dropped connection must not post twice."""
        abhilash, _, conversation_id = await two_people(client, second_device)
        message_id = new_id()

        first = await send(client, abhilash, conversation_id, "only once", id=message_id)
        retry = await send(client, abhilash, conversation_id, "only once", id=message_id)

        assert first.json()["seq"] == retry.json()["seq"]
        assert first.json()["id"] == retry.json()["id"]

        history = await client.get(
            f"/v1/conversations/{conversation_id}/messages",
            headers=auth_headers(abhilash),
        )
        assert len(history.json()["messages"]) == 1

    async def test_cannot_hijack_someone_elses_message_id(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, uday, conversation_id = await two_people(client, second_device)
        message_id = new_id()
        await send(client, abhilash, conversation_id, "mine", id=message_id)

        response = await send(second_device, uday, conversation_id, "yours", id=message_id)
        assert response.status_code == 403

    async def test_concurrent_sends_get_distinct_gapless_sequences(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The property every client's sync depends on.

        A duplicate sequence means someone sees a message twice; a hole means
        someone misses one forever. Ten simultaneous sends must produce
        exactly 1..10.
        """
        abhilash, uday, conversation_id = await two_people(client, second_device)

        responses = await asyncio.gather(
            *[
                send(
                    client if i % 2 == 0 else second_device,
                    abhilash if i % 2 == 0 else uday,
                    conversation_id,
                    f"concurrent {i}",
                )
                for i in range(10)
            ]
        )

        assert all(r.status_code == 201 for r in responses)
        sequences = sorted(r.json()["seq"] for r in responses)
        assert sequences == list(range(1, 11))

    async def test_rejects_an_empty_message(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _, conversation_id = await two_people(client, second_device)
        response = await send(client, abhilash, conversation_id, "   ")
        assert response.status_code == 422

    async def test_non_members_cannot_send_or_even_see_it_exists(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """A stranger gets 404, not 403 — otherwise the status code itself
        confirms the conversation exists."""
        _, _, conversation_id = await two_people(client, second_device)
        stranger = await register(client, email="stranger@example.com", display_name="Nobody")

        sent = await send(client, stranger, conversation_id, "let me in")
        seen = await client.get(
            f"/v1/conversations/{conversation_id}", headers=auth_headers(stranger)
        )
        assert sent.status_code == 404
        assert seen.status_code == 404

    async def test_reply_must_be_in_the_same_conversation(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _, conversation_id = await two_people(client, second_device)
        other = await register(client, email="third@example.com", display_name="Third")
        elsewhere = await open_direct(client, abhilash, other["user"]["id"])

        stray = await send(client, abhilash, elsewhere["id"], "over here")
        response = await send(
            client,
            abhilash,
            conversation_id,
            "replying",
            reply_to_id=stray.json()["id"],
        )
        assert response.status_code == 422


class TestSync:
    async def test_after_seq_returns_only_what_was_missed(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The reconnect path: a client that was offline replays the gap."""
        abhilash, uday, conversation_id = await two_people(client, second_device)
        for i in range(1, 6):
            await send(client, abhilash, conversation_id, f"message {i}")

        response = await second_device.get(
            f"/v1/conversations/{conversation_id}/messages",
            params={"after_seq": 2},
            headers=auth_headers(uday),
        )
        body = response.json()

        assert [m["seq"] for m in body["messages"]] == [3, 4, 5]
        assert body["conversation_last_seq"] == 5

    async def test_a_caught_up_client_gets_nothing(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, uday, conversation_id = await two_people(client, second_device)
        await send(client, abhilash, conversation_id, "hello")

        response = await second_device.get(
            f"/v1/conversations/{conversation_id}/messages",
            params={"after_seq": 1},
            headers=auth_headers(uday),
        )
        assert response.json()["messages"] == []
        assert response.json()["has_more"] is False

    async def test_history_comes_back_oldest_first(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """So a client never has to reverse a page before rendering it."""
        abhilash, _, conversation_id = await two_people(client, second_device)
        for i in range(1, 4):
            await send(client, abhilash, conversation_id, f"message {i}")

        response = await client.get(
            f"/v1/conversations/{conversation_id}/messages",
            headers=auth_headers(abhilash),
        )
        assert [m["seq"] for m in response.json()["messages"]] == [1, 2, 3]

    async def test_scrollback_pages_upwards(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _, conversation_id = await two_people(client, second_device)
        for i in range(1, 8):
            await send(client, abhilash, conversation_id, f"message {i}")

        response = await client.get(
            f"/v1/conversations/{conversation_id}/messages",
            params={"before_seq": 4, "limit": 2},
            headers=auth_headers(abhilash),
        )
        body = response.json()
        assert [m["seq"] for m in body["messages"]] == [2, 3]
        assert body["has_more"] is True


class TestEachPageIsOneConversation:
    """Checked because the alternative explanation had to be ruled out.

    Three chats on a phone all showed the same conversation's messages. That
    is either a client reusing state or a server answering with the wrong
    rows, and the two are indistinguishable from the screen — so this pins
    the server end rather than reasoning about it from the query.

    The cause turned out to be the client: the thread screen is a tab route
    and so is never remounted, and it merged each page into the array it
    already held. These stay anyway. "The server is obviously fine" is what
    anybody would have said about the fence endpoint that was returning 404
    for two days.
    """

    async def test_two_conversations_do_not_share_their_messages(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _uday, with_uday = await two_people(client, second_device)
        hari = await register(second_device, email="hari@example.com", display_name="Hari")
        with_hari = (await open_direct(client, abhilash, hari["user"]["id"]))["id"]

        for i in range(1, 4):
            await send(client, abhilash, with_hari, f"hari {i}")
        await send(client, abhilash, with_uday, "uday only")

        busy = await client.get(
            f"/v1/conversations/{with_hari}/messages", headers=auth_headers(abhilash)
        )
        quiet = await client.get(
            f"/v1/conversations/{with_uday}/messages", headers=auth_headers(abhilash)
        )

        assert [m["body"] for m in busy.json()["messages"]] == ["hari 1", "hari 2", "hari 3"]
        assert [m["body"] for m in quiet.json()["messages"]] == ["uday only"]
        # And every row says which conversation it is from, which is what
        # lets the client's socket handlers and its state refuse the rest.
        for message in quiet.json()["messages"]:
            assert message["conversation_id"] == with_uday

    async def test_the_sequence_numbers_are_per_conversation(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Which is why a client must never merge two of them by `seq`.

        Both conversations start at 1. A client holding one array keyed on
        sequence has two different messages claiming the same place in it.
        """
        abhilash, _uday, with_uday = await two_people(client, second_device)
        hari = await register(second_device, email="hari2@example.com", display_name="Hari")
        with_hari = (await open_direct(client, abhilash, hari["user"]["id"]))["id"]

        first = await send(client, abhilash, with_hari, "hello Hari")
        second = await send(client, abhilash, with_uday, "hello Uday")

        assert first.json()["seq"] == 1
        assert second.json()["seq"] == 1

    async def test_the_last_seq_is_the_asked_for_conversation_s(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The watermark the read ticks are drawn from.

        This one *was* right, which is why the ticks differed per chat while
        the messages did not — the detail that identified the bug as the
        client's message list rather than anything here.
        """
        abhilash, _uday, with_uday = await two_people(client, second_device)
        hari = await register(second_device, email="hari3@example.com", display_name="Hari")
        with_hari = (await open_direct(client, abhilash, hari["user"]["id"]))["id"]
        for i in range(5):
            await send(client, abhilash, with_hari, f"hari {i}")
        await send(client, abhilash, with_uday, "uday")

        quiet = await client.get(
            f"/v1/conversations/{with_uday}/messages", headers=auth_headers(abhilash)
        )

        assert quiet.json()["conversation_last_seq"] == 1

    async def test_a_conversation_you_are_not_in_is_not_readable(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The other way this symptom could have been caused, and worse.

        A thread showing somebody else's messages is a bug. A thread showing
        them from a conversation the reader is not a member of is a leak.
        """
        _abhilash, uday, _with_uday = await two_people(client, second_device)
        outsider = await register(second_device, email="nosy@example.com", display_name="Nosy")
        theirs = await open_direct(client, _abhilash, uday["user"]["id"])

        response = await second_device.get(
            f"/v1/conversations/{theirs['id']}/messages", headers=auth_headers(outsider)
        )

        assert response.status_code in (403, 404)


class TestNeitherClientMergesTwoConversations:
    """The bug was in the clients, so this is where it is pinned.

    Both thread views are long-lived components that are **not** remounted
    when another chat is opened: the phone's is a route in the tab navigator,
    the web's is one element in one place in the tree with a changing prop.
    Both held a bare array of messages and merged each page into it, so
    opening a second chat merged that page into the first chat's messages and
    the busiest conversation dominated every thread.

    Read from Python because the web app has no test runner — the same
    arrangement `test_transcript_language.py` uses, and the reason it exists:
    a rule that has to hold in two codebases is checked from the one place
    that can see both.
    """

    MOBILE = (
        Path(__file__).resolve().parents[3]
        / "apps"
        / "mobile"
        / "app"
        / "(app)"
        / "thread"
        / "[id].tsx"
    )
    WEB = (
        Path(__file__).resolve().parents[3]
        / "apps"
        / "web"
        / "components"
        / "chat"
        / "thread.tsx"
    )

    def test_both_render_from_the_tagged_view(self) -> None:
        for path in (self.MOBILE, self.WEB):
            source = path.read_text(encoding="utf-8")
            assert "shownFor(loaded," in source, (
                f"{path.name} renders from raw state again, which is the bug"
            )

    def test_neither_holds_an_untagged_message_list(self) -> None:
        """A `useState<PendingMessage[]>` here is the bug by definition."""
        for path in (self.MOBILE, self.WEB):
            source = path.read_text(encoding="utf-8")
            assert "useState<PendingMessage[]>" not in source, (
                f"{path.name} holds a message list with no conversation on it"
            )

    def test_both_libraries_carry_the_rule(self) -> None:
        """Two copies, deliberately, and each says so.

        `mergeMessages` has been duplicated between the clients since the
        beginning — the cost of that arrangement is that a fix has to be made
        twice, and this is what notices when it was only made once.
        """
        root = Path(__file__).resolve().parents[3] / "apps"
        for path in (root / "mobile" / "lib" / "chat.ts", root / "web" / "lib" / "chat.ts"):
            source = path.read_text(encoding="utf-8")
            for name in (
                "export interface Loaded",
                "export function shownFor",
                "export function writeLoaded",
            ):
                assert name in source, f"{path.parts[-3]}/{path.name} is missing {name}"


class TestReadState:
    async def test_unread_count_reflects_the_watermark(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, uday, conversation_id = await two_people(client, second_device)
        for i in range(3):
            await send(client, abhilash, conversation_id, f"message {i}")

        listing = await second_device.get("/v1/conversations", headers=auth_headers(uday))
        assert listing.json()["conversations"][0]["unread_count"] == 3

        await second_device.post(
            f"/v1/conversations/{conversation_id}/read",
            json={"last_read_seq": 3},
            headers=auth_headers(uday),
        )
        after = await second_device.get("/v1/conversations", headers=auth_headers(uday))
        assert after.json()["conversations"][0]["unread_count"] == 0

    async def test_the_sender_has_no_unread_of_their_own(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _, conversation_id = await two_people(client, second_device)
        await send(client, abhilash, conversation_id, "mine")

        listing = await client.get("/v1/conversations", headers=auth_headers(abhilash))
        assert listing.json()["conversations"][0]["unread_count"] == 0

    async def test_read_position_never_moves_backwards(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """A late or out-of-order receipt must not un-read messages."""
        abhilash, uday, conversation_id = await two_people(client, second_device)
        for i in range(3):
            await send(client, abhilash, conversation_id, f"message {i}")

        await second_device.post(
            f"/v1/conversations/{conversation_id}/read",
            json={"last_read_seq": 3},
            headers=auth_headers(uday),
        )
        late = await second_device.post(
            f"/v1/conversations/{conversation_id}/read",
            json={"last_read_seq": 1},
            headers=auth_headers(uday),
        )
        assert late.json()["last_read_seq"] == 3

    async def test_read_position_cannot_exceed_what_exists(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, uday, conversation_id = await two_people(client, second_device)
        await send(client, abhilash, conversation_id, "one")

        response = await second_device.post(
            f"/v1/conversations/{conversation_id}/read",
            json={"last_read_seq": 9999},
            headers=auth_headers(uday),
        )
        assert response.json()["last_read_seq"] == 1


class TestEditAndDelete:
    async def test_author_can_edit(self, client: AsyncClient, second_device: AsyncClient) -> None:
        abhilash, _, conversation_id = await two_people(client, second_device)
        sent = await send(client, abhilash, conversation_id, "teh typo")

        response = await client.patch(
            f"/v1/messages/{sent.json()['id']}",
            json={"body": "the typo"},
            headers=auth_headers(abhilash),
        )
        assert response.json()["body"] == "the typo"
        assert response.json()["edited_at"] is not None

    async def test_others_cannot_edit(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, uday, conversation_id = await two_people(client, second_device)
        sent = await send(client, abhilash, conversation_id, "mine")

        response = await second_device.patch(
            f"/v1/messages/{sent.json()['id']}",
            json={"body": "not yours"},
            headers=auth_headers(uday),
        )
        assert response.status_code == 403

    async def test_delete_is_soft_and_keeps_the_sequence(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Removing the row would put a hole in every client's sync position."""
        abhilash, _, conversation_id = await two_people(client, second_device)
        await send(client, abhilash, conversation_id, "one")
        second = await send(client, abhilash, conversation_id, "two")
        await send(client, abhilash, conversation_id, "three")

        deleted = await client.delete(
            f"/v1/messages/{second.json()['id']}", headers=auth_headers(abhilash)
        )
        assert deleted.json()["deleted_at"] is not None
        assert deleted.json()["body"] is None

        history = await client.get(
            f"/v1/conversations/{conversation_id}/messages",
            headers=auth_headers(abhilash),
        )
        assert [m["seq"] for m in history.json()["messages"]] == [1, 2, 3]


class TestContacts:
    async def test_add_and_list_by_email(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash = await register(client, email="abhilash@example.com")
        await register(second_device, email="uday@example.com", display_name="Uday")

        added = await client.post(
            "/v1/contacts",
            json={"email": "uday@example.com"},
            headers=auth_headers(abhilash),
        )
        assert added.status_code == 201
        assert added.json()["display_name"] == "Uday"

        listing = await client.get("/v1/contacts", headers=auth_headers(abhilash))
        assert [c["display_name"] for c in listing.json()["contacts"]] == ["Uday"]

    async def test_adding_twice_is_not_an_error(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash = await register(client, email="abhilash@example.com")
        await register(second_device, email="uday@example.com", display_name="Uday")

        for _ in range(2):
            response = await client.post(
                "/v1/contacts",
                json={"email": "uday@example.com"},
                headers=auth_headers(abhilash),
            )
            assert response.status_code == 201

        listing = await client.get("/v1/contacts", headers=auth_headers(abhilash))
        assert len(listing.json()["contacts"]) == 1

    async def test_unknown_email_does_not_confirm_whether_it_exists(
        self, client: AsyncClient
    ) -> None:
        abhilash = await register(client)
        response = await client.post(
            "/v1/contacts",
            json={"email": "nobody@example.com"},
            headers=auth_headers(abhilash),
        )
        assert response.status_code == 404
        assert "No Tok-Tok account" in response.json()["message"]

    async def test_messaging_raises_the_contact_prior(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """P5's resolver leans on this when a spoken name is ambiguous."""
        abhilash, _, conversation_id = await two_people(client, second_device)
        await client.post(
            "/v1/contacts",
            json={"email": "uday@example.com"},
            headers=auth_headers(abhilash),
        )

        before = await client.get("/v1/contacts", headers=auth_headers(abhilash))
        assert before.json()["contacts"][0]["interaction_score"] == 0.0

        await send(client, abhilash, conversation_id, "hello")

        after = await client.get("/v1/contacts", headers=auth_headers(abhilash))
        assert after.json()["contacts"][0]["interaction_score"] > 0.0

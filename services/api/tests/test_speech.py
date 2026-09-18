"""Languages, translation and read-back.

Runs against the stub translator, which marks text rather than translating
it — so these assert the *plumbing*: who may translate what, that the cache
works, that a message already in the reader's language is left alone, and
that unavailable synthesis says so instead of handing back a broken link.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, open_direct, register, send

pytestmark = pytest.mark.integration

PASSWORD = "a-fine-passphrase-here"


async def two_people(
    client: AsyncClient, second_device: AsyncClient
) -> tuple[dict[str, Any], dict[str, Any], str]:
    abhilash = await register(
        client, email="abhilash@example.com", display_name="Abhilash", password=PASSWORD
    )
    uday = await register(
        second_device, email="uday@example.com", display_name="Uday", password=PASSWORD
    )
    conversation = await open_direct(client, abhilash, uday["user"]["id"])
    return abhilash, uday, conversation["id"]


async def set_language(client: AsyncClient, session: dict[str, Any], tag: str) -> None:
    response = await client.patch(
        "/v1/users/me", json={"preferred_language": tag}, headers=auth_headers(session)
    )
    assert response.status_code == 200, response.text


class TestLanguageList:
    async def test_lists_the_launch_languages_in_their_own_scripts(
        self, client: AsyncClient
    ) -> None:
        me = await register(client, password=PASSWORD)
        response = await client.get("/v1/languages", headers=auth_headers(me))
        body = response.json()

        assert response.status_code == 200
        by_tag = {entry["tag"]: entry for entry in body["languages"]}
        assert set(by_tag) == {"en-IN", "hi-IN", "te-IN"}
        assert by_tag["te-IN"]["native_name"] == "తెలుగు"
        assert by_tag["hi-IN"]["native_name"] == "हिन्दी"
        assert body["default"] == "en-IN"

    async def test_carries_the_script_for_each(self, client: AsyncClient) -> None:
        me = await register(client, password=PASSWORD)
        response = await client.get("/v1/languages", headers=auth_headers(me))
        scripts = {e["tag"]: e["script"] for e in response.json()["languages"]}
        assert scripts == {"en-IN": "Latn", "hi-IN": "Deva", "te-IN": "Telu"}

    async def test_is_readable_before_signing_up(self, client: AsyncClient) -> None:
        """The sign-up form offers a language picker, and someone choosing how
        to read the interface has not got an account yet. Nothing here is
        private — it is which languages this deployment speaks."""
        response = await client.get("/v1/languages")
        assert response.status_code == 200
        assert len(response.json()["languages"]) == 3


class TestTranslating:
    async def test_a_member_can_translate_a_message(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, uday, conversation_id = await two_people(client, second_device)
        await set_language(second_device, uday, "te-IN")
        sent = await send(client, abhilash, conversation_id, "Standup moved to ten")

        response = await second_device.post(
            f"/v1/messages/{sent.json()['id']}/translate",
            json={},
            headers=auth_headers(uday),
        )
        body = response.json()

        assert response.status_code == 200, response.text
        assert body["language"] == "te-IN", "defaults to the reader's own language"
        assert body["translated"] is True
        assert body["cached"] is False

    async def test_the_second_reader_gets_the_cached_copy(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """A group message gets opened by everyone in the group. Paying for
        the same sentence once per reader is the same result at N times the
        cost."""
        abhilash, uday, conversation_id = await two_people(client, second_device)
        sent = await send(client, abhilash, conversation_id, "Deploy is done")

        first = await second_device.post(
            f"/v1/messages/{sent.json()['id']}/translate",
            json={"target_language": "te-IN"},
            headers=auth_headers(uday),
        )
        second = await client.post(
            f"/v1/messages/{sent.json()['id']}/translate",
            json={"target_language": "te-IN"},
            headers=auth_headers(abhilash),
        )

        assert first.json()["cached"] is False
        assert second.json()["cached"] is True
        assert second.json()["text"] == first.json()["text"]

    async def test_an_explicit_target_overrides_the_reader_preference(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, uday, conversation_id = await two_people(client, second_device)
        await set_language(second_device, uday, "te-IN")
        sent = await send(client, abhilash, conversation_id, "Ready for review")

        response = await second_device.post(
            f"/v1/messages/{sent.json()['id']}/translate",
            json={"target_language": "hi-IN"},
            headers=auth_headers(uday),
        )
        assert response.json()["language"] == "hi-IN"

    async def test_an_unknown_language_degrades_rather_than_failing(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Asking for Tamil should give English, not an error — a message in a
        language we do not speak should still arrive."""
        abhilash, uday, conversation_id = await two_people(client, second_device)
        sent = await send(client, abhilash, conversation_id, "Hello")

        response = await second_device.post(
            f"/v1/messages/{sent.json()['id']}/translate",
            json={"target_language": "ta-IN"},
            headers=auth_headers(uday),
        )
        assert response.status_code == 200
        assert response.json()["language"] == "en-IN"

    async def test_an_empty_message_has_nothing_to_translate(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, uday, conversation_id = await two_people(client, second_device)
        sent = await send(client, abhilash, conversation_id, "to be deleted")
        await client.delete(f"/v1/messages/{sent.json()['id']}", headers=auth_headers(abhilash))

        response = await second_device.post(
            f"/v1/messages/{sent.json()['id']}/translate",
            json={},
            headers=auth_headers(uday),
        )
        assert response.status_code == 422

    async def test_non_members_cannot_translate(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Translating is still reading, so it takes the same permission."""
        abhilash, _, conversation_id = await two_people(client, second_device)
        sent = await send(client, abhilash, conversation_id, "Private")
        stranger = await register(
            client, email="stranger@example.com", display_name="Nobody", password=PASSWORD
        )

        response = await client.post(
            f"/v1/messages/{sent.json()['id']}/translate",
            json={},
            headers=auth_headers(stranger),
        )
        assert response.status_code == 404

    async def test_an_unknown_message_is_a_404(self, client: AsyncClient) -> None:
        me = await register(client, password=PASSWORD)
        response = await client.post(
            "/v1/messages/01J000000000000000000000ZZ/translate",
            json={},
            headers=auth_headers(me),
        )
        assert response.status_code == 404


class TestReadBack:
    async def test_says_when_synthesis_is_unavailable(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The stub produces no audio. Reporting that beats handing back a
        link to an empty file that fails silently in the player."""
        abhilash, uday, conversation_id = await two_people(client, second_device)
        sent = await send(client, abhilash, conversation_id, "Read this to me")

        response = await second_device.post(
            f"/v1/messages/{sent.json()['id']}/speak",
            json={},
            headers=auth_headers(uday),
        )
        body = response.json()

        assert response.status_code == 200, response.text
        assert body["available"] is False
        assert body["url"] is None
        assert body["provider"] == "stub"

    async def test_reads_in_the_readers_language_by_default(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Reading Telugu text with an English voice produces something
        nobody can follow, so the language is the reader's."""
        abhilash, uday, conversation_id = await two_people(client, second_device)
        await set_language(second_device, uday, "te-IN")
        sent = await send(client, abhilash, conversation_id, "Standup at ten")

        response = await second_device.post(
            f"/v1/messages/{sent.json()['id']}/speak",
            json={},
            headers=auth_headers(uday),
        )
        assert response.json()["language"] == "te-IN"

    async def test_non_members_cannot_listen(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _, conversation_id = await two_people(client, second_device)
        sent = await send(client, abhilash, conversation_id, "Private")
        stranger = await register(
            client, email="stranger@example.com", display_name="Nobody", password=PASSWORD
        )

        response = await client.post(
            f"/v1/messages/{sent.json()['id']}/speak",
            json={},
            headers=auth_headers(stranger),
        )
        assert response.status_code == 404

"""Media: upload tickets, verification on attach, and download authorisation.

These run against MinIO, so the "ask storage what is actually there" path is
exercised for real rather than mocked — which is the point, because that check
is the one standing between the allowlist and a client that lies.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, open_direct, register
from toktok.api.rate_limit import upload_ticket_rate_limit
from toktok.modules.media.rules import MAX_BYTES

pytestmark = pytest.mark.integration

# A real 1x1 PNG, so Pillow and MinIO both see something valid.
PNG_BYTES = bytes.fromhex(
    "89504e470d0a1a0a0000000d494844520000000100000001080600000"
    "01f15c4890000000d49444154789c6360000002000100050001"
    "0a2db4000000000049454e44ae426082"
)
#: One past this is refused, which is what `TestTicketsAreRationed` checks.
UPLOAD_TICKETS_PER_WINDOW = upload_ticket_rate_limit.limit

PDF_BYTES = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


async def two_people(
    client: AsyncClient, second_device: AsyncClient
) -> tuple[dict[str, Any], dict[str, Any], str]:
    abhilash = await register(client, email="abhilash@example.com", display_name="Abhilash")
    uday = await register(second_device, email="uday@example.com", display_name="Uday")
    conversation = await open_direct(client, abhilash, uday["user"]["id"])
    return abhilash, uday, conversation["id"]


async def ticket(
    client: AsyncClient, session: dict[str, Any], conversation_id: str, mime: str, size: int
) -> httpx.Response:
    return await client.post(
        f"/v1/media/conversations/{conversation_id}/uploads",
        json={"mime_type": mime, "size_bytes": size},
        headers=auth_headers(session),
    )


async def upload(ticket_body: dict[str, Any], data: bytes, mime: str) -> int:
    """POST straight to storage, exactly as a browser would."""
    async with httpx.AsyncClient(timeout=30) as http:
        response = await http.post(
            ticket_body["upload_url"],
            data=ticket_body["fields"],
            files={"file": ("upload.bin", data, mime)},
        )
    return response.status_code


class TestTickets:
    async def test_issues_a_ticket_for_an_allowed_type(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _, conversation_id = await two_people(client, second_device)
        response = await ticket(client, abhilash, conversation_id, "image/png", 5_000)
        body = response.json()

        assert response.status_code == 201
        assert body["kind"] == "image"
        # The server chose the key; the client never gets to say where its
        # bytes land.
        assert body["storage_key"].startswith(
            f"conversations/{conversation_id}/{abhilash['user']['id']}/"
        )
        assert body["storage_key"].endswith(".png")

    @pytest.mark.parametrize(
        "mime",
        ["application/x-msdownload", "text/html", "application/zip", "image/svg+xml"],
        ids=["executable", "html", "archive", "svg"],
    )
    async def test_refuses_types_that_are_not_on_the_allowlist(
        self, client: AsyncClient, second_device: AsyncClient, mime: str
    ) -> None:
        """An allowlist fails closed. SVG is excluded on purpose: it is a
        document that can carry script, not an inert picture."""
        abhilash, _, conversation_id = await two_people(client, second_device)
        response = await ticket(client, abhilash, conversation_id, mime, 1_000)
        assert response.status_code == 422

    async def test_refuses_an_oversized_claim(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _, conversation_id = await two_people(client, second_device)
        response = await ticket(
            client, abhilash, conversation_id, "image/png", MAX_BYTES["image"] + 1
        )
        assert response.status_code == 422

    async def test_non_members_get_no_ticket(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        _, _, conversation_id = await two_people(client, second_device)
        stranger = await register(client, email="stranger@example.com", display_name="Nobody")
        response = await ticket(client, stranger, conversation_id, "image/png", 1_000)
        assert response.status_code == 404


class TestSendingFiles:
    async def test_image_round_trip(self, client: AsyncClient, second_device: AsyncClient) -> None:
        abhilash, uday, conversation_id = await two_people(client, second_device)

        issued = (
            await ticket(client, abhilash, conversation_id, "image/png", len(PNG_BYTES))
        ).json()
        assert await upload(issued, PNG_BYTES, "image/png") in (200, 204)

        sent = await client.post(
            f"/v1/conversations/{conversation_id}/messages",
            json={
                "type": "image",
                "body": "the login screen",
                "attachments": [
                    {"storage_key": issued["storage_key"], "original_filename": "screen.png"}
                ],
            },
            headers=auth_headers(abhilash),
        )
        body = sent.json()

        assert sent.status_code == 201, sent.text
        assert body["type"] == "image"
        assert body["body"] == "the login screen"
        assert len(body["attachments"]) == 1
        assert body["attachments"][0]["mime_type"] == "image/png"
        assert body["attachments"][0]["size_bytes"] == len(PNG_BYTES)
        assert body["attachments"][0]["original_filename"] == "screen.png"

        # The recipient sees it too.
        history = await second_device.get(
            f"/v1/conversations/{conversation_id}/messages", headers=auth_headers(uday)
        )
        assert history.json()["messages"][-1]["attachments"][0]["kind"] == "image"

    async def test_document_round_trip(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _, conversation_id = await two_people(client, second_device)

        issued = (
            await ticket(client, abhilash, conversation_id, "application/pdf", len(PDF_BYTES))
        ).json()
        assert await upload(issued, PDF_BYTES, "application/pdf") in (200, 204)

        sent = await client.post(
            f"/v1/conversations/{conversation_id}/messages",
            json={
                "type": "file",
                "attachments": [
                    {"storage_key": issued["storage_key"], "original_filename": "spec.pdf"}
                ],
            },
            headers=auth_headers(abhilash),
        )
        assert sent.status_code == 201, sent.text
        assert sent.json()["attachments"][0]["kind"] == "document"

    async def test_voice_note_round_trip(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _, conversation_id = await two_people(client, second_device)
        audio = b"\x1a\x45\xdf\xa3" + b"\x00" * 2048

        issued = (await ticket(client, abhilash, conversation_id, "audio/webm", len(audio))).json()
        assert await upload(issued, audio, "audio/webm") in (200, 204)

        sent = await client.post(
            f"/v1/conversations/{conversation_id}/messages",
            json={
                "type": "voice",
                "attachments": [{"storage_key": issued["storage_key"]}],
                "voice": {"duration_ms": 3400, "waveform_peaks": [0.1, 0.8, 0.3, 0.6]},
            },
            headers=auth_headers(abhilash),
        )
        body = sent.json()

        assert sent.status_code == 201, sent.text
        assert body["voice"]["duration_ms"] == 3400
        assert body["voice"]["waveform_peaks"] == [0.1, 0.8, 0.3, 0.6]
        # Not transcribed yet — that is P5.
        assert body["voice"]["transcript"] is None

    async def test_a_voice_message_needs_its_duration(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _, conversation_id = await two_people(client, second_device)
        audio = b"\x1a\x45\xdf\xa3" + b"\x00" * 512
        issued = (await ticket(client, abhilash, conversation_id, "audio/webm", len(audio))).json()
        await upload(issued, audio, "audio/webm")

        response = await client.post(
            f"/v1/conversations/{conversation_id}/messages",
            json={"type": "voice", "attachments": [{"storage_key": issued["storage_key"]}]},
            headers=auth_headers(abhilash),
        )
        assert response.status_code == 422

    async def test_a_media_message_with_nothing_attached_is_refused(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _, conversation_id = await two_people(client, second_device)
        response = await client.post(
            f"/v1/conversations/{conversation_id}/messages",
            json={"type": "image", "body": "look at this"},
            headers=auth_headers(abhilash),
        )
        assert response.status_code == 422


class TestVerificationOnAttach:
    async def test_an_unfinished_upload_is_refused(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """A ticket is permission to upload, not evidence that one happened."""
        abhilash, _, conversation_id = await two_people(client, second_device)
        issued = (await ticket(client, abhilash, conversation_id, "image/png", 5_000)).json()

        response = await client.post(
            f"/v1/conversations/{conversation_id}/messages",
            json={"type": "image", "attachments": [{"storage_key": issued["storage_key"]}]},
            headers=auth_headers(abhilash),
        )
        assert response.status_code == 422
        assert "did not finish" in response.json()["message"]

    async def test_cannot_attach_another_persons_upload(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The key encodes who uploaded it, so this is a structural check."""
        abhilash, uday, conversation_id = await two_people(client, second_device)

        issued = (
            await ticket(client, abhilash, conversation_id, "image/png", len(PNG_BYTES))
        ).json()
        await upload(issued, PNG_BYTES, "image/png")

        response = await second_device.post(
            f"/v1/conversations/{conversation_id}/messages",
            json={"type": "image", "attachments": [{"storage_key": issued["storage_key"]}]},
            headers=auth_headers(uday),
        )
        assert response.status_code == 403

    @pytest.mark.parametrize(
        "key",
        [
            "conversations/other-conversation/someone/file.png",
            "avatars/someone/portrait.png",
            "conversations/{conversation}/{user}/../../../etc/passwd",
        ],
        ids=["another conversation", "an avatar", "traversal"],
    )
    async def test_rejects_keys_outside_the_callers_prefix(
        self, client: AsyncClient, second_device: AsyncClient, key: str
    ) -> None:
        abhilash, _, conversation_id = await two_people(client, second_device)
        concrete = key.format(conversation=conversation_id, user=abhilash["user"]["id"])

        response = await client.post(
            f"/v1/conversations/{conversation_id}/messages",
            json={"type": "image", "attachments": [{"storage_key": concrete}]},
            headers=auth_headers(abhilash),
        )
        assert response.status_code == 403

    async def test_a_filename_cannot_escape_its_directory(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _, conversation_id = await two_people(client, second_device)
        issued = (
            await ticket(client, abhilash, conversation_id, "image/png", len(PNG_BYTES))
        ).json()
        await upload(issued, PNG_BYTES, "image/png")

        sent = await client.post(
            f"/v1/conversations/{conversation_id}/messages",
            json={
                "type": "image",
                "attachments": [
                    {
                        "storage_key": issued["storage_key"],
                        "original_filename": "../../../etc/passwd",
                    }
                ],
            },
            headers=auth_headers(abhilash),
        )
        assert sent.json()["attachments"][0]["original_filename"] == "passwd"


class TestDeletingRemovesEveryObject:
    """A deleted message must not leave bytes behind.

    The original was always removed. The thumbnail was not: the worker
    writes it after the fact under its own key in `meta`, and the purge only
    knew about `storage_key`. Nothing pointed at the leftover once the row
    was gone, so it was invisible — and on a metered bucket, permanent.

    Found by deleting a probe image against real storage and then listing
    the bucket, which is the only way it could have been found.
    """

    async def test_a_thumbnail_does_not_outlive_its_message(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        from toktok.db.models import Attachment
        from toktok.db.session import session_scope
        from toktok.providers.registry import get_storage_provider

        abhilash, _, conversation_id = await two_people(client, second_device)
        issued = (
            await ticket(client, abhilash, conversation_id, "image/png", len(PNG_BYTES))
        ).json()
        assert await upload(issued, PNG_BYTES, "image/png") in (200, 204)
        sent = await client.post(
            f"/v1/conversations/{conversation_id}/messages",
            json={
                "type": "image",
                "attachments": [
                    {"storage_key": issued["storage_key"], "original_filename": "screen.png"}
                ],
            },
            headers=auth_headers(abhilash),
        )
        message = sent.json()
        attachment = message["attachments"][0]

        # Stand in for the worker, which runs out of process here.
        thumbnail_key = f"{issued['storage_key'].rsplit('.', 1)[0]}_thumb.jpg"
        storage = get_storage_provider()
        await storage.put_object(
            storage_key=thumbnail_key, data=b"a thumbnail", mime_type="image/jpeg"
        )
        async with session_scope() as db:
            row = await db.get(Attachment, attachment["id"])
            assert row is not None
            row.meta = {**(row.meta or {}), "thumbnail_key": thumbnail_key}

        assert await storage.head_object(storage_key=thumbnail_key) is not None

        deleted = await client.delete(
            f"/v1/messages/{message['id']}", headers=auth_headers(abhilash)
        )
        assert deleted.status_code == 200

        assert await storage.head_object(storage_key=issued["storage_key"]) is None
        assert await storage.head_object(storage_key=thumbnail_key) is None


class TestEditingMedia:
    async def test_a_caption_on_an_image_cannot_be_edited(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Both clients hide Edit on anything but text, on the strength of this.

        `MessageService.edit` refuses a non-text message outright, so the web
        bubble and the Android long-press both check `type == "text"` before
        offering the action. If that rule ever relaxed, those checks would
        silently become wrong in the other direction — the UI withholding
        something the server would now allow — so the rule is pinned here rather
        than left as an implementation detail of the service.
        """
        abhilash, _, conversation_id = await two_people(client, second_device)
        issued = (
            await ticket(client, abhilash, conversation_id, "image/png", len(PNG_BYTES))
        ).json()
        await upload(issued, PNG_BYTES, "image/png")
        sent = await client.post(
            f"/v1/conversations/{conversation_id}/messages",
            json={
                "type": "image",
                "body": "the lgoin screen",
                "attachments": [{"storage_key": issued["storage_key"]}],
            },
            headers=auth_headers(abhilash),
        )
        assert sent.status_code == 201, sent.text

        response = await client.patch(
            f"/v1/messages/{sent.json()['id']}",
            json={"body": "the login screen"},
            headers=auth_headers(abhilash),
        )
        assert response.status_code == 422
        # The typo stands, which is the point: the caption is part of a record
        # that includes bytes somebody may already have downloaded.
        assert sent.json()["body"] == "the lgoin screen"


class TestDownloads:
    async def test_members_get_a_link(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, uday, conversation_id = await two_people(client, second_device)
        issued = (
            await ticket(client, abhilash, conversation_id, "image/png", len(PNG_BYTES))
        ).json()
        await upload(issued, PNG_BYTES, "image/png")
        sent = await client.post(
            f"/v1/conversations/{conversation_id}/messages",
            json={"type": "image", "attachments": [{"storage_key": issued["storage_key"]}]},
            headers=auth_headers(abhilash),
        )
        attachment_id = sent.json()["attachments"][0]["id"]

        response = await second_device.get(
            f"/v1/media/attachments/{attachment_id}/url", headers=auth_headers(uday)
        )
        assert response.status_code == 200

        # And the link actually serves the bytes.
        async with httpx.AsyncClient(timeout=30) as http:
            fetched = await http.get(response.json()["url"])
        assert fetched.status_code == 200
        assert fetched.content == PNG_BYTES

    async def test_thumbnail_falls_back_to_the_original(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The worker runs out of band, so a picture requested a moment after
        sending has no thumbnail yet. Serving nothing would leave a hole in the
        thread; serving the original shows the picture."""
        abhilash, _, conversation_id = await two_people(client, second_device)
        issued = (
            await ticket(client, abhilash, conversation_id, "image/png", len(PNG_BYTES))
        ).json()
        await upload(issued, PNG_BYTES, "image/png")
        sent = await client.post(
            f"/v1/conversations/{conversation_id}/messages",
            json={"type": "image", "attachments": [{"storage_key": issued["storage_key"]}]},
            headers=auth_headers(abhilash),
        )
        attachment_id = sent.json()["attachments"][0]["id"]

        response = await client.get(
            f"/v1/media/attachments/{attachment_id}/url",
            params={"variant": "thumbnail"},
            headers=auth_headers(abhilash),
        )
        assert response.status_code == 200

        async with httpx.AsyncClient(timeout=30) as http:
            fetched = await http.get(response.json()["url"])
        assert fetched.status_code == 200
        assert fetched.content == PNG_BYTES

    async def test_a_thumbnail_needs_the_same_membership(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """A preview is still the picture. It cannot be the weaker door."""
        abhilash, _, conversation_id = await two_people(client, second_device)
        issued = (
            await ticket(client, abhilash, conversation_id, "image/png", len(PNG_BYTES))
        ).json()
        await upload(issued, PNG_BYTES, "image/png")
        sent = await client.post(
            f"/v1/conversations/{conversation_id}/messages",
            json={"type": "image", "attachments": [{"storage_key": issued["storage_key"]}]},
            headers=auth_headers(abhilash),
        )
        attachment_id = sent.json()["attachments"][0]["id"]

        stranger = await register(client, email="stranger@example.com", display_name="Nobody")
        response = await client.get(
            f"/v1/media/attachments/{attachment_id}/url",
            params={"variant": "thumbnail"},
            headers=auth_headers(stranger),
        )
        assert response.status_code == 404

    async def test_non_members_get_nothing(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """A presigned URL is a bearer token for the object, so it must not
        reach anyone who could not already see the message."""
        abhilash, _, conversation_id = await two_people(client, second_device)
        issued = (
            await ticket(client, abhilash, conversation_id, "image/png", len(PNG_BYTES))
        ).json()
        await upload(issued, PNG_BYTES, "image/png")
        sent = await client.post(
            f"/v1/conversations/{conversation_id}/messages",
            json={"type": "image", "attachments": [{"storage_key": issued["storage_key"]}]},
            headers=auth_headers(abhilash),
        )
        attachment_id = sent.json()["attachments"][0]["id"]

        stranger = await register(client, email="stranger@example.com", display_name="Nobody")
        response = await client.get(
            f"/v1/media/attachments/{attachment_id}/url", headers=auth_headers(stranger)
        )
        assert response.status_code == 404

    async def test_deleting_a_message_removes_the_file(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Otherwise the picture stays reachable to anyone holding a link."""
        abhilash, _, conversation_id = await two_people(client, second_device)
        issued = (
            await ticket(client, abhilash, conversation_id, "image/png", len(PNG_BYTES))
        ).json()
        await upload(issued, PNG_BYTES, "image/png")
        sent = await client.post(
            f"/v1/conversations/{conversation_id}/messages",
            json={"type": "image", "attachments": [{"storage_key": issued["storage_key"]}]},
            headers=auth_headers(abhilash),
        )
        attachment_id = sent.json()["attachments"][0]["id"]

        await client.delete(f"/v1/messages/{sent.json()['id']}", headers=auth_headers(abhilash))

        gone = await client.get(
            f"/v1/media/attachments/{attachment_id}/url", headers=auth_headers(abhilash)
        )
        assert gone.status_code == 404


class TestTicketsAreRationed:
    async def test_minting_tickets_in_a_loop_is_refused(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """An upload ticket is permission to put bytes in storage.

        The bytes never pass through the API, so nothing in the request path
        would notice a client minting tickets in a loop — and every one that
        gets used costs storage. This endpoint had no limit at all.

        Proven through the route rather than against the limiter, because what
        can silently go wrong is the dependency not being attached: the unit
        tests in test_rate_limit.py assert which limiter each endpoint should
        use, and none of them would notice a `dependencies=[...]` that was
        never added.
        """
        abhilash, _, conversation_id = await two_people(client, second_device)

        statuses = set()
        # One past the limit. The window is five minutes, so these all land in
        # the same bucket however fast the suite runs.
        for _ in range(UPLOAD_TICKETS_PER_WINDOW + 1):
            response = await ticket(client, abhilash, conversation_id, "image/png", 1_000)
            statuses.add(response.status_code)

        assert 201 in statuses, "ordinary ticket requests must still succeed"
        assert 429 in statuses, "a loop must eventually be refused"

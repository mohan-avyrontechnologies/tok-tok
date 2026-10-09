"""Analysing a file that was sent in a conversation.

The attachment half of Phase 6. `documents.attachment_id` has existed since the
table was created — the model's own docstring describes a document "that came
from a message" — and nothing ever set it. Chat attachments were uploaded,
delivered and rendered, and no part of the product could say what was in one.

What these tests are about is almost entirely *who* and *how often*, because
those are the two ways this feature can be wrong in a way nobody notices: a
stored reading handed to somebody who was never in the conversation, and a
model call paid for twice over.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, open_direct, register

pytestmark = pytest.mark.integration

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d494844520000000100000001080600000"
    "01f15c4890000000d49444154789c6360000002000100050001"
    "0a2db4000000000049454e44ae426082"
)
TEXT = b"The notice period is thirty days.\n\nEither party may terminate.\n"


async def two_people(
    client: AsyncClient, second_device: AsyncClient
) -> tuple[dict[str, Any], dict[str, Any], str]:
    abhilash = await register(client, email="abhilash@example.com", display_name="Abhilash")
    uday = await register(second_device, email="uday@example.com", display_name="Uday")
    conversation = await open_direct(client, abhilash, uday["user"]["id"])
    return abhilash, uday, conversation["id"]


async def send_file(
    client: AsyncClient,
    session: dict[str, Any],
    conversation_id: str,
    *,
    data: bytes,
    mime: str,
    kind: str,
    filename: str | None = "notes.txt",
) -> str:
    """Send a file the way a client does, and return its attachment id."""
    ticket = (
        await client.post(
            f"/v1/media/conversations/{conversation_id}/uploads",
            json={"mime_type": mime, "size_bytes": len(data)},
            headers=auth_headers(session),
        )
    ).json()

    async with httpx.AsyncClient(timeout=30) as http:
        uploaded = await http.post(
            ticket["upload_url"],
            data=ticket["fields"],
            files={"file": ("upload.bin", data, mime)},
        )
    assert uploaded.status_code in (200, 204), uploaded.text

    attachment: dict[str, Any] = {"storage_key": ticket["storage_key"]}
    if filename is not None:
        attachment["original_filename"] = filename

    sent = await client.post(
        f"/v1/conversations/{conversation_id}/messages",
        json={"type": kind, "attachments": [attachment]},
        headers=auth_headers(session),
    )
    assert sent.status_code == 201, sent.text
    return str(sent.json()["attachments"][0]["id"])


async def analyse(
    client: AsyncClient, session: dict[str, Any], attachment_id: str
) -> httpx.Response:
    return await client.post(
        f"/v1/documents/attachments/{attachment_id}", headers=auth_headers(session)
    )


async def upload_document(
    client: AsyncClient, session: dict[str, Any], *, filename: str = "contract.txt"
) -> httpx.Response:
    """A file uploaded to the Documents screen, with no attachment behind it."""
    return await client.post(
        "/v1/documents",
        files={"file": (filename, TEXT, "text/plain")},
        headers=auth_headers(session),
    )


class TestReadingAnAttachment:
    async def test_a_document_sent_in_a_chat_becomes_answerable(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _, conversation_id = await two_people(client, second_device)
        attachment_id = await send_file(
            client, abhilash, conversation_id, data=TEXT, mime="text/plain", kind="file"
        )

        created = await analyse(client, abhilash, attachment_id)
        body = created.json()

        assert created.status_code == 201, created.text
        assert body["status"] == "ready"
        assert body["chunk_count"] >= 1

        # And it answers, through the same endpoint a directly uploaded
        # document uses. That is the point of routing this through
        # `DocumentService` rather than building a second pipeline.
        answered = await client.post(
            f"/v1/documents/{body['id']}/ask",
            json={"question": "What is the notice period?"},
            headers=auth_headers(abhilash),
        )
        assert answered.status_code == 200, answered.text

    async def test_the_second_request_costs_nothing(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """201 then 200, and the same row both times.

        `attachment_id` is unique, so an attachment has at most one reading.
        In a group several people tap the same picture; each after the first
        gets the stored analysis rather than a second model call and a second
        wording of the same file.
        """
        abhilash, _, conversation_id = await two_people(client, second_device)
        attachment_id = await send_file(
            client, abhilash, conversation_id, data=TEXT, mime="text/plain", kind="file"
        )

        first = await analyse(client, abhilash, attachment_id)
        again = await analyse(client, abhilash, attachment_id)

        assert first.status_code == 201
        assert again.status_code == 200
        assert first.json()["id"] == again.json()["id"]

    async def test_the_other_member_gets_the_same_reading(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Shared, because the file is shared.

        Both people can already open the message. Giving the second a reading
        of their own would pay twice for one picture and produce two slightly
        different descriptions of it.
        """
        abhilash, uday, conversation_id = await two_people(client, second_device)
        attachment_id = await send_file(
            client, abhilash, conversation_id, data=TEXT, mime="text/plain", kind="file"
        )

        mine = await analyse(client, abhilash, attachment_id)
        theirs = await analyse(second_device, uday, attachment_id)

        assert theirs.status_code == 200
        assert theirs.json()["id"] == mine.json()["id"]

    async def test_either_member_may_be_the_first_to_ask(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The recipient, not the sender, is usually the one who wants this.

        Somebody is sent a bill and taps "Summarise this document". Owning the
        row follows from asking first, and has nothing to do with who uploaded
        the file.
        """
        abhilash, uday, conversation_id = await two_people(client, second_device)
        attachment_id = await send_file(
            client, abhilash, conversation_id, data=TEXT, mime="text/plain", kind="file"
        )

        theirs = await analyse(second_device, uday, attachment_id)

        assert theirs.status_code == 201, theirs.text
        assert theirs.json()["status"] == "ready"


class TestWhoMayRead:
    """Membership of the conversation, and nothing else.

    The file is reachable only through `MediaService.readable`, which is the
    same check `download_url` makes before handing out a presigned link — a
    reading of a file discloses its contents just as the file does.
    """

    async def test_a_stranger_is_refused(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _, conversation_id = await two_people(client, second_device)
        attachment_id = await send_file(
            client, abhilash, conversation_id, data=TEXT, mime="text/plain", kind="file"
        )
        stranger = await register(client, email="nobody@example.com", display_name="Nobody")

        refused = await analyse(client, stranger, attachment_id)

        assert refused.status_code == 404

    async def test_a_stranger_is_refused_even_once_it_exists(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The dedupe path has to check too.

        Returning a stored reading without authorising would make every
        analysis readable by anyone who could guess an attachment id — and the
        early return is exactly where that check is easy to forget.
        """
        abhilash, _, conversation_id = await two_people(client, second_device)
        attachment_id = await send_file(
            client, abhilash, conversation_id, data=TEXT, mime="text/plain", kind="file"
        )
        assert (await analyse(client, abhilash, attachment_id)).status_code == 201

        stranger = await register(client, email="nobody@example.com", display_name="Nobody")
        refused = await analyse(client, stranger, attachment_id)

        assert refused.status_code == 404

    async def test_an_attachment_that_does_not_exist_is_a_404(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _, _ = await two_people(client, second_device)

        missing = await analyse(client, abhilash, "01M0000000000000000000NONE")

        assert missing.status_code == 404

    async def test_a_withdrawn_message_cannot_be_analysed(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Deleting purges the object, and analysing would undo the deletion.

        `MessageService.delete` removes the bytes from storage, so there is
        nothing left to read — and a reading produced afterwards would put the
        contents of a withdrawn message back in front of somebody.
        """
        abhilash, _, conversation_id = await two_people(client, second_device)
        ticket = (
            await client.post(
                f"/v1/media/conversations/{conversation_id}/uploads",
                json={"mime_type": "text/plain", "size_bytes": len(TEXT)},
                headers=auth_headers(abhilash),
            )
        ).json()
        async with httpx.AsyncClient(timeout=30) as http:
            await http.post(
                ticket["upload_url"],
                data=ticket["fields"],
                files={"file": ("notes.txt", TEXT, "text/plain")},
            )
        sent = await client.post(
            f"/v1/conversations/{conversation_id}/messages",
            json={
                "type": "file",
                "attachments": [
                    {"storage_key": ticket["storage_key"], "original_filename": "notes.txt"}
                ],
            },
            headers=auth_headers(abhilash),
        )
        message = sent.json()
        attachment_id = message["attachments"][0]["id"]

        await client.delete(f"/v1/messages/{message['id']}", headers=auth_headers(abhilash))
        refused = await analyse(client, abhilash, attachment_id)

        assert refused.status_code == 404


class TestNamingTheFileForTheReader:
    async def test_a_picture_with_no_filename_still_takes_the_vision_route(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The case that would silently fail.

        `is_image` and `extract_text` both decide what a file is from its
        suffix, and an attachment need not have a name — several pickers hand
        over a photo with none. Without `describable_name` an ordinary PNG
        would miss the vision route, reach `extract_text`, and be refused as
        an unreadable type.
        """
        abhilash, _, conversation_id = await two_people(client, second_device)
        attachment_id = await send_file(
            client,
            abhilash,
            conversation_id,
            data=PNG,
            mime="image/png",
            kind="image",
            filename=None,
        )

        analysed = await analyse(client, abhilash, attachment_id)

        # The stub vision provider returns placeholder prose, so what matters
        # is that it was *reached*: a refusal would be a 422 naming the type.
        assert analysed.status_code == 201, analysed.text
        assert analysed.json()["status"] == "ready"

    async def test_a_filename_with_the_wrong_extension_is_corrected(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The stored mime type wins over whatever the device called it.

        `MediaService` verified the type against the object in storage when
        the message was sent, which is more than can be said for the name.
        """
        abhilash, _, conversation_id = await two_people(client, second_device)
        attachment_id = await send_file(
            client,
            abhilash,
            conversation_id,
            data=PNG,
            mime="image/png",
            kind="image",
            filename="screenshot",
        )

        analysed = await analyse(client, abhilash, attachment_id)

        assert analysed.status_code == 201, analysed.text
        assert analysed.json()["filename"].endswith(".png")


class TestWhoMayAskAboutAnAttachment:
    """Reading is conversation-wide; the Documents screen is not.

    Before this, `get` scoped by owner in the query — correct for a file
    somebody uploaded to their own Documents screen, and wrong the moment a
    document could come from a message. The second member of a conversation
    could create the analysis and then not be allowed to ask it anything.

    Two ways to be allowed and only one of them is ownership, so each is
    checked here from both sides: the member who is in, and the stranger who
    is not.
    """

    async def test_the_other_member_may_ask(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The gap F4 closes.

        They can already open the message. A description of what is in the
        file discloses nothing the file does not.
        """
        abhilash, uday, conversation_id = await two_people(client, second_device)
        attachment_id = await send_file(
            client, abhilash, conversation_id, data=TEXT, mime="text/plain", kind="file"
        )
        document_id = (await analyse(client, abhilash, attachment_id)).json()["id"]

        asked = await second_device.post(
            f"/v1/documents/{document_id}/ask",
            json={"question": "What is the notice period?"},
            headers=auth_headers(uday),
        )

        assert asked.status_code == 200, asked.text

    async def test_the_other_member_may_read_it(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, uday, conversation_id = await two_people(client, second_device)
        attachment_id = await send_file(
            client, abhilash, conversation_id, data=TEXT, mime="text/plain", kind="file"
        )
        document_id = (await analyse(client, abhilash, attachment_id)).json()["id"]

        fetched = await second_device.get(
            f"/v1/documents/{document_id}", headers=auth_headers(uday)
        )

        assert fetched.status_code == 200
        assert fetched.json()["id"] == document_id

    async def test_a_stranger_may_not_ask(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _, conversation_id = await two_people(client, second_device)
        attachment_id = await send_file(
            client, abhilash, conversation_id, data=TEXT, mime="text/plain", kind="file"
        )
        document_id = (await analyse(client, abhilash, attachment_id)).json()["id"]
        stranger = await register(client, email="nobody@example.com", display_name="Nobody")

        asked = await client.post(
            f"/v1/documents/{document_id}/ask",
            json={"question": "What is the notice period?"},
            headers=auth_headers(stranger),
        )

        # Missing rather than forbidden: a stranger learns nothing about
        # whether the document exists.
        assert asked.status_code == 404

    async def test_a_stranger_may_not_read_it(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, _, conversation_id = await two_people(client, second_device)
        attachment_id = await send_file(
            client, abhilash, conversation_id, data=TEXT, mime="text/plain", kind="file"
        )
        document_id = (await analyse(client, abhilash, attachment_id)).json()["id"]
        stranger = await register(client, email="nobody@example.com", display_name="Nobody")

        fetched = await client.get(f"/v1/documents/{document_id}", headers=auth_headers(stranger))

        assert fetched.status_code == 404

    async def test_leaving_the_conversation_ends_the_access(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Authorisation is membership *now*, not membership once.

        The check is a join against `conversation_members`, so it answers the
        current question rather than a remembered one — which is what makes
        removing somebody from a group actually remove their access.
        """
        abhilash = await register(client, email="abhilash@example.com", display_name="Abhilash")
        uday = await register(second_device, email="uday@example.com", display_name="Uday")
        group = (
            await client.post(
                "/v1/groups",
                json={"title": "Payments", "member_ids": [uday["user"]["id"]]},
                headers=auth_headers(abhilash),
            )
        ).json()
        attachment_id = await send_file(
            client, abhilash, group["id"], data=TEXT, mime="text/plain", kind="file"
        )
        document_id = (await analyse(client, abhilash, attachment_id)).json()["id"]

        # In the group: allowed.
        assert (
            await second_device.get(f"/v1/documents/{document_id}", headers=auth_headers(uday))
        ).status_code == 200

        removed = await client.delete(
            f"/v1/groups/{group['id']}/members/{uday['user']['id']}",
            headers=auth_headers(abhilash),
        )
        assert removed.status_code == 204

        # Out of the group: not.
        assert (
            await second_device.get(f"/v1/documents/{document_id}", headers=auth_headers(uday))
        ).status_code == 404


class TestDirectUploadsStayPrivate:
    """Widening `get` must not have widened anything else.

    A file uploaded to the Documents screen has no attachment, so the
    conversation branch of the authorisation can never match it. The outer
    joins are what keep it readable by its owner at all — an inner join would
    have made every direct upload invisible, including to the person who
    uploaded it.
    """

    async def test_its_owner_can_still_read_it(self, client: AsyncClient) -> None:
        session = await register(client, email="abhilash@example.com", display_name="Abhilash")
        document_id = (await upload_document(client, session)).json()["id"]

        fetched = await client.get(f"/v1/documents/{document_id}", headers=auth_headers(session))

        assert fetched.status_code == 200

    async def test_nobody_else_can(self, client: AsyncClient, second_device: AsyncClient) -> None:
        mine = await register(client, email="abhilash@example.com", display_name="Abhilash")
        theirs = await register(second_device, email="uday@example.com", display_name="Uday")
        document_id = (await upload_document(client, mine)).json()["id"]

        assert (
            await second_device.get(f"/v1/documents/{document_id}", headers=auth_headers(theirs))
        ).status_code == 404
        assert (
            await second_device.post(
                f"/v1/documents/{document_id}/ask",
                json={"question": "anything"},
                headers=auth_headers(theirs),
            )
        ).status_code == 404

    async def test_sharing_a_conversation_is_not_enough(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The subtle one.

        Being in a conversation with somebody grants nothing about the files
        they uploaded elsewhere. Only an attachment *in that conversation*
        does, and a direct upload has none.
        """
        abhilash, uday, _ = await two_people(client, second_device)
        document_id = (await upload_document(client, abhilash)).json()["id"]

        assert (
            await second_device.get(f"/v1/documents/{document_id}", headers=auth_headers(uday))
        ).status_code == 404


class TestRemovingIsNotReading:
    """`get` admits members; nothing that changes the document may.

    Widening the reader without this would have granted every member the
    ability to delete a reading everybody else was using — the kind of
    accident that follows from one function serving two purposes.
    """

    async def test_a_member_cannot_delete_the_shared_reading(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, uday, conversation_id = await two_people(client, second_device)
        attachment_id = await send_file(
            client, abhilash, conversation_id, data=TEXT, mime="text/plain", kind="file"
        )
        document_id = (await analyse(client, abhilash, attachment_id)).json()["id"]

        refused = await second_device.delete(
            f"/v1/documents/{document_id}", headers=auth_headers(uday)
        )

        assert refused.status_code == 404
        # And it is still there for everybody.
        assert (
            await second_device.get(f"/v1/documents/{document_id}", headers=auth_headers(uday))
        ).status_code == 200

    async def test_even_its_owner_cannot_delete_it_directly(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """It is scoped to the conversation, not to whoever asked first.

        Removing it individually would be lossy for everybody else and
        pointless — the next member to tap would pay for it again. The message
        is what removes it.
        """
        abhilash, _, conversation_id = await two_people(client, second_device)
        attachment_id = await send_file(
            client, abhilash, conversation_id, data=TEXT, mime="text/plain", kind="file"
        )
        document_id = (await analyse(client, abhilash, attachment_id)).json()["id"]

        refused = await client.delete(
            f"/v1/documents/{document_id}", headers=auth_headers(abhilash)
        )

        assert refused.status_code == 422
        assert "Delete the message" in refused.text

    async def test_deleting_the_message_takes_the_reading_with_it(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """By cascade from the attachment row, which `delete` relies on.

        `MessageService.delete` removes the attachment row outright, and
        `documents.attachment_id` cascades — so withdrawing a message really
        does withdraw what was read from it, rather than leaving a description
        of its contents answerable.
        """
        abhilash, _, conversation_id = await two_people(client, second_device)
        ticket = (
            await client.post(
                f"/v1/media/conversations/{conversation_id}/uploads",
                json={"mime_type": "text/plain", "size_bytes": len(TEXT)},
                headers=auth_headers(abhilash),
            )
        ).json()
        async with httpx.AsyncClient(timeout=30) as http:
            await http.post(
                ticket["upload_url"],
                data=ticket["fields"],
                files={"file": ("notes.txt", TEXT, "text/plain")},
            )
        message = (
            await client.post(
                f"/v1/conversations/{conversation_id}/messages",
                json={
                    "type": "file",
                    "attachments": [
                        {"storage_key": ticket["storage_key"], "original_filename": "notes.txt"}
                    ],
                },
                headers=auth_headers(abhilash),
            )
        ).json()
        document_id = (await analyse(client, abhilash, message["attachments"][0]["id"])).json()[
            "id"
        ]

        await client.delete(f"/v1/messages/{message['id']}", headers=auth_headers(abhilash))

        gone = await client.get(f"/v1/documents/{document_id}", headers=auth_headers(abhilash))
        assert gone.status_code == 404


class TestTheDocumentsListIsOnlyYourUploads:
    async def test_a_reading_from_a_chat_is_not_listed(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """It belongs to the conversation and is reached from the thread.

        Listing it would put a file somebody else sent among *your* documents,
        and in a group only whoever asked first would see it there — an
        asymmetry that means nothing to anybody.
        """
        abhilash, _, conversation_id = await two_people(client, second_device)
        attachment_id = await send_file(
            client, abhilash, conversation_id, data=TEXT, mime="text/plain", kind="file"
        )
        analysed = (await analyse(client, abhilash, attachment_id)).json()["id"]

        listed = await client.get("/v1/documents", headers=auth_headers(abhilash))

        assert listed.status_code == 200
        assert analysed not in [d["id"] for d in listed.json()["documents"]]

    async def test_a_direct_upload_still_is(self, client: AsyncClient) -> None:
        session = await register(client, email="abhilash@example.com", display_name="Abhilash")
        uploaded = (await upload_document(client, session)).json()["id"]

        listed = await client.get("/v1/documents", headers=auth_headers(session))

        assert uploaded in [d["id"] for d in listed.json()["documents"]]


class TestQuestionsStayPrivate:
    """One member's questions are not another's business.

    Nothing stores them — there is no questions table and `ask` returns an
    answer without writing a row — so the privacy is structural rather than
    enforced. These tests are what keep it that way: if somebody later adds
    persistence, the assertion that asking changes nothing another member can
    see is what should fail.
    """

    async def test_asking_leaves_nothing_behind_for_the_other_member(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        abhilash, uday, conversation_id = await two_people(client, second_device)
        attachment_id = await send_file(
            client, abhilash, conversation_id, data=TEXT, mime="text/plain", kind="file"
        )
        document_id = (await analyse(client, abhilash, attachment_id)).json()["id"]

        before = (
            await second_device.get(f"/v1/documents/{document_id}", headers=auth_headers(uday))
        ).json()

        asked = await client.post(
            f"/v1/documents/{document_id}/ask",
            json={"question": "Is there an indemnity clause?"},
            headers=auth_headers(abhilash),
        )
        assert asked.status_code == 200

        after = (
            await second_device.get(f"/v1/documents/{document_id}", headers=auth_headers(uday))
        ).json()

        # The document is unchanged by having been asked something. Nothing
        # about the question or its answer is visible to anybody else.
        assert before == after

    async def test_an_answer_is_not_stored_on_the_document(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The document carries its summary, not a history of questions."""
        abhilash, _, conversation_id = await two_people(client, second_device)
        attachment_id = await send_file(
            client, abhilash, conversation_id, data=TEXT, mime="text/plain", kind="file"
        )
        document_id = (await analyse(client, abhilash, attachment_id)).json()["id"]

        await client.post(
            f"/v1/documents/{document_id}/ask",
            json={"question": "Is there an indemnity clause?"},
            headers=auth_headers(abhilash),
        )

        fetched = (
            await client.get(f"/v1/documents/{document_id}", headers=auth_headers(abhilash))
        ).json()

        assert "indemnity" not in str(fetched).lower()

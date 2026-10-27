"""Voice routing, end to end.

The brief's example is the first test: say "send this to Abhilash and Uday"
and two messages arrive, one each. Everything after that is the ways it must
refuse.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import DEFAULT_PASSWORD, auth_headers, register
from toktok.db.models import User
from toktok.db.session import session_scope

pytestmark = pytest.mark.integration

PASSWORD = "a-fine-passphrase-here"


async def person(client: AsyncClient, name: str) -> dict[str, Any]:
    return await register(
        client, email=f"{name.lower()}@example.com", display_name=name, password=PASSWORD
    )


async def address_book(
    client: AsyncClient, speaker: dict[str, Any], *names: str
) -> dict[str, dict[str, Any]]:
    """Register people and add them to the speaker's contacts.

    Contacts are the candidate set: the resolver must never be able to route
    to a stranger, however well the name matches.
    """
    people: dict[str, dict[str, Any]] = {}
    for name in names:
        account = await person(client, name)
        people[name] = account
        response = await client.post(
            "/v1/contacts",
            json={"email": f"{name.lower()}@example.com"},
            headers=auth_headers(speaker),
        )
        assert response.status_code == 201, response.text
    return people


async def route(client: AsyncClient, speaker: dict[str, Any], transcript: str) -> dict[str, Any]:
    response = await client.post(
        "/v1/ai/route", json={"transcript": transcript}, headers=auth_headers(speaker)
    )
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


class TestTheBriefsExample:
    async def test_send_this_to_abhilash_and_uday(self, client: AsyncClient) -> None:
        """Two names, two messages, one each."""
        speaker = await person(client, "Speaker")
        people = await address_book(client, speaker, "Abhilash", "Uday", "Priya")

        routing = await route(
            client,
            speaker,
            "Hey, today you need to complete the login logic. Send this to Abhilash and Uday.",
        )

        assert routing["intent"] == "send_message"
        assert routing["message_body"] == ("Hey, today you need to complete the login logic.")
        assert [t["spoken"] for t in routing["targets"]] == ["Abhilash", "Uday"]
        assert all(t["decision"] == "confident" for t in routing["targets"])
        assert routing["requires_confirmation"] is False

        sent = await client.post(
            f"/v1/ai/routings/{routing['id']}/send", headers=auth_headers(speaker)
        )
        delivery = sent.json()

        assert sent.status_code == 200, sent.text
        assert len(delivery["message_ids"]) == 2
        assert delivery["auto_sent"] is True
        assert delivery["undo_seconds"] > 0

        # Each of them has it, and Priya does not.
        for name, expected in (("Abhilash", 1), ("Uday", 1), ("Priya", 0)):
            listing = await client.get("/v1/conversations", headers=auth_headers(people[name]))
            received = sum(
                1
                for c in listing.json()["conversations"]
                if c["last_message"] and "login logic" in (c["last_message"]["body"] or "")
            )
            assert received == expected, f"{name} should have {expected}"

    async def test_send_this_to_the_developers(self, client: AsyncClient) -> None:
        """A group is recognised — and still asks, because of the blast radius."""
        speaker = await person(client, "Speaker")
        people = await address_book(client, speaker, "Abhilash", "Uday")
        group = await client.post(
            "/v1/groups",
            json={
                "title": "Developers",
                "member_ids": [people[n]["user"]["id"] for n in ("Abhilash", "Uday")],
            },
            headers=auth_headers(speaker),
        )

        routing = await route(client, speaker, "Deploy is done. Send this to the developers.")
        target = routing["targets"][0]

        assert target["decision"] == "ambiguous"
        assert "groups are always confirmed" in target["reason"]
        assert target["candidates"][0]["target_id"] == group.json()["id"]
        assert target["candidates"][0]["target_type"] == "group"
        assert routing["requires_confirmation"] is True


class TestRefusing:
    async def test_a_name_nobody_answers_to_is_unresolved(self, client: AsyncClient) -> None:
        speaker = await person(client, "Speaker")
        await address_book(client, speaker, "Abhilash")

        routing = await route(client, speaker, "Standup at ten. Send this to Bartholomew.")
        assert routing["targets"][0]["decision"] == "unresolved"
        assert routing["requires_confirmation"] is True

    async def test_two_people_with_one_name_asks(self, client: AsyncClient) -> None:
        """The dangerous case: certain about the name, uncertain about the
        person."""
        speaker = await person(client, "Speaker")
        for email, name in (("priya@example.com", "Priya"), ("priyab@example.com", "Priya")):
            await register(client, email=email, display_name=name, password=PASSWORD)
            await client.post("/v1/contacts", json={"email": email}, headers=auth_headers(speaker))

        routing = await route(client, speaker, "Ready for review. Send this to Priya.")
        target = routing["targets"][0]

        assert target["decision"] == "ambiguous"
        assert len(target["candidates"]) >= 2
        assert routing["requires_confirmation"] is True

    async def test_a_note_with_no_instruction_is_not_routed(self, client: AsyncClient) -> None:
        speaker = await person(client, "Speaker")
        await address_book(client, speaker, "Abhilash")

        routing = await route(client, speaker, "Just thinking out loud about the schema.")
        assert routing["intent"] == "unknown"
        assert routing["targets"] == []
        assert routing["requires_confirmation"] is True

    async def test_partial_certainty_is_not_certainty(self, client: AsyncClient) -> None:
        """One name recognised and one not must not send half the message.

        Delivering to the person we recognised and silently dropping the other
        is its own failure — the speaker believes both received it.
        """
        speaker = await person(client, "Speaker")
        await address_book(client, speaker, "Abhilash")

        routing = await route(
            client, speaker, "Standup at ten. Send this to Abhilash and Bartholomew."
        )
        assert routing["requires_confirmation"] is True

        sent = await client.post(
            f"/v1/ai/routings/{routing['id']}/send", headers=auth_headers(speaker)
        )
        assert sent.status_code == 422

    async def test_a_colleague_is_found_but_not_written_to_unseen(
        self, client: AsyncClient
    ) -> None:
        """This rule changed deliberately, and it is worth saying why.

        It used to read "a stranger is not a candidate": an account that was
        not in the speaker's contacts had to be unreachable, however exactly
        the name matched. That was right while Tok-Tok was an address book.

        It stopped being right once Tok-Tok grew a directory — departments,
        roles, an administrator who adds people to groups. In an
        organisation everyone registered is a colleague, and refusing to
        find them meant saying a name reached nobody while that person sat
        in the admin dashboard.

        What survives is the half that protects anyone: they are *found*,
        and then shown. A colleague the speaker has never messaged is never
        written to before a human has looked at it.
        """
        speaker = await person(client, "Speaker")
        await person(client, "Abhilash")  # registered, deliberately not a contact

        routing = await route(client, speaker, "Hello. Send this to Abhilash.")
        assert "Abhilash" in [c["display_name"] for c in routing["targets"][0]["candidates"]]
        assert routing["requires_confirmation"] is True

        # And the auto-send route refuses it, not just the flag on the response.
        sent = await client.post(
            f"/v1/ai/routings/{routing['id']}/send", headers=auth_headers(speaker)
        )
        assert sent.status_code == 422


class TestConfirming:
    async def test_choosing_a_recipient_sends_it(self, client: AsyncClient) -> None:
        speaker = await person(client, "Speaker")
        people = await address_book(client, speaker, "Abhilash", "Uday")

        routing = await route(client, speaker, "Ship it. Send this to the developers.")
        # Nothing resolved, so the user picks.
        confirmed = await client.post(
            f"/v1/ai/routings/{routing['id']}/confirm",
            json={"target_ids": [people["Uday"]["user"]["id"]]},
            headers=auth_headers(speaker),
        )
        delivery = confirmed.json()

        assert confirmed.status_code == 200, confirmed.text
        assert delivery["auto_sent"] is False
        assert delivery["undo_seconds"] == 0, "a deliberate send needs no undo"
        assert len(delivery["message_ids"]) == 1

    async def test_the_words_can_be_corrected_before_sending(self, client: AsyncClient) -> None:
        """A transcript is a guess at what was said. The speaker gets the
        last word."""
        speaker = await person(client, "Speaker")
        people = await address_book(client, speaker, "Abhilash")

        routing = await route(client, speaker, "Ship it. Send this to Abhilash.")
        await client.post(
            f"/v1/ai/routings/{routing['id']}/confirm",
            json={
                "target_ids": [people["Abhilash"]["user"]["id"]],
                "message_body": "Ship it after the review",
            },
            headers=auth_headers(speaker),
        )

        listing = await client.get("/v1/conversations", headers=auth_headers(people["Abhilash"]))
        assert listing.json()["conversations"][0]["last_message"]["body"] == (
            "Ship it after the review"
        )

    async def test_cannot_confirm_a_recipient_outside_the_address_book(
        self, client: AsyncClient
    ) -> None:
        """The chosen ids are re-checked, not trusted. Otherwise a client
        could confirm its way to anyone on the platform."""
        speaker = await person(client, "Speaker")
        await address_book(client, speaker, "Abhilash")
        stranger = await person(client, "Stranger")

        routing = await route(client, speaker, "Hello. Send this to Abhilash.")
        response = await client.post(
            f"/v1/ai/routings/{routing['id']}/confirm",
            json={"target_ids": [stranger["user"]["id"]]},
            headers=auth_headers(speaker),
        )
        assert response.status_code == 403

    async def test_someone_elses_routing_is_invisible(self, client: AsyncClient) -> None:
        speaker = await person(client, "Speaker")
        await address_book(client, speaker, "Abhilash")
        intruder = await person(client, "Intruder")

        routing = await route(client, speaker, "Secret. Send this to Abhilash.")
        response = await client.post(
            f"/v1/ai/routings/{routing['id']}/cancel", headers=auth_headers(intruder)
        )
        assert response.status_code == 404

    async def test_a_cancelled_routing_cannot_be_sent(self, client: AsyncClient) -> None:
        speaker = await person(client, "Speaker")
        await address_book(client, speaker, "Abhilash")

        routing = await route(client, speaker, "Never mind. Send this to Abhilash.")
        await client.post(f"/v1/ai/routings/{routing['id']}/cancel", headers=auth_headers(speaker))
        response = await client.post(
            f"/v1/ai/routings/{routing['id']}/send", headers=auth_headers(speaker)
        )
        assert response.status_code == 422


class TestUndo:
    async def test_an_auto_sent_message_can_be_taken_back(self, client: AsyncClient) -> None:
        speaker = await person(client, "Speaker")
        people = await address_book(client, speaker, "Abhilash")

        routing = await route(client, speaker, "Wrong message. Send this to Abhilash.")
        await client.post(f"/v1/ai/routings/{routing['id']}/send", headers=auth_headers(speaker))

        undone = await client.post(
            f"/v1/ai/routings/{routing['id']}/undo", headers=auth_headers(speaker)
        )
        assert undone.status_code == 204

        listing = await client.get("/v1/conversations", headers=auth_headers(people["Abhilash"]))
        last = listing.json()["conversations"][0]["last_message"]
        assert last["deleted_at"] is not None
        assert last["body"] is None

    async def test_a_confirmed_message_is_not_undoable(self, client: AsyncClient) -> None:
        """Something the user chose is theirs. Deleting it is the ordinary
        delete, not a special apology from the feature."""
        speaker = await person(client, "Speaker")
        people = await address_book(client, speaker, "Abhilash")

        routing = await route(client, speaker, "Hello. Send this to the developers.")
        await client.post(
            f"/v1/ai/routings/{routing['id']}/confirm",
            json={"target_ids": [people["Abhilash"]["user"]["id"]]},
            headers=auth_headers(speaker),
        )

        response = await client.post(
            f"/v1/ai/routings/{routing['id']}/undo", headers=auth_headers(speaker)
        )
        assert response.status_code == 422
        assert "sent deliberately" in response.json()["message"]


class TestAuditTrail:
    async def test_every_delivery_is_recorded_with_its_evidence(self, client: AsyncClient) -> None:
        """What makes routing accuracy measurable in production rather than
        anecdotal — and what answers "why did it go there" afterwards."""
        from sqlalchemy import select

        from toktok.db.models import AuditLog
        from toktok.db.session import session_scope

        speaker = await person(client, "Speaker")
        await address_book(client, speaker, "Abhilash", "Uday")

        routing = await route(client, speaker, "Standup at ten. Send this to Abhilash.")
        await client.post(f"/v1/ai/routings/{routing['id']}/send", headers=auth_headers(speaker))

        async with session_scope() as db:
            entry = await db.scalar(
                select(AuditLog).where(
                    AuditLog.action == "ai_router.delivered",
                    AuditLog.target_id == routing["id"],
                )
            )

        assert entry is not None, "the delivery was not recorded"
        assert entry.meta["transcript"] == "Standup at ten. Send this to Abhilash."
        assert entry.meta["auto_sent"] is True
        assert len(entry.meta["message_ids"]) == 1

        # The losing candidates are kept too: without them a misroute can only
        # be guessed at after the fact.
        ranked = entry.meta["evidence"]["resolutions"][0]["ranked"]
        assert ranked, "no candidate evidence was stored"
        assert "signals" in ranked[0]
        assert {"exact", "phonetic", "fuzzy", "prior"} <= set(ranked[0]["signals"])


class TestTranscription:
    """The stage that turns recorded speech into words.

    With no engine configured these assert the *plumbing* — that audio is
    accepted, validated, hinted with the speaker's own contact names, and
    reported honestly as a stub rather than passed off as heard speech.
    """

    async def test_accepts_a_recording_and_says_it_is_a_stub(self, client: AsyncClient) -> None:
        speaker = await person(client, "Speaker")

        response = await client.post(
            "/v1/ai/transcribe",
            files={"audio": ("utterance.webm", b"\x1a\x45\xdf\xa3" + b"0" * 4096, "audio/webm")},
            headers=auth_headers(speaker),
        )

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["provider"] == "stub"
        # The interface keys off this to ask for typed words instead of
        # showing placeholder text as though someone had said it.
        assert body["stub"] is True
        assert body["confidence"] == 0.0
        assert body["duration_ms"] > 0
        assert body["text"]

    async def test_the_transcript_feeds_the_router(self, client: AsyncClient) -> None:
        """The two stages compose: whatever comes back can be routed."""
        speaker = await person(client, "Speaker")
        await address_book(client, speaker, "Abhilash")

        heard = await client.post(
            "/v1/ai/transcribe",
            files={"audio": ("utterance.webm", b"0" * 2048, "audio/webm")},
            headers=auth_headers(speaker),
        )
        assert heard.status_code == 200, heard.text

        # The speaker corrects what was misheard before anything resolves,
        # which is the entire reason the stages are separate.
        routing = await route(client, speaker, "send this to Abhilash")
        assert [t["decision"] for t in routing["targets"]] == ["confident"]

    async def test_refuses_a_file_that_is_not_audio(self, client: AsyncClient) -> None:
        speaker = await person(client, "Speaker")

        response = await client.post(
            "/v1/ai/transcribe",
            files={"audio": ("notes.pdf", b"%PDF-1.4 not audio", "application/pdf")},
            headers=auth_headers(speaker),
        )

        assert response.status_code == 422, response.text

    async def test_refuses_an_oversized_recording(self, client: AsyncClient) -> None:
        """Bounded on the server, not on the client's word for it."""
        speaker = await person(client, "Speaker")

        response = await client.post(
            "/v1/ai/transcribe",
            files={"audio": ("long.webm", b"0" * (8 * 1024 * 1024 + 64), "audio/webm")},
            headers=auth_headers(speaker),
        )

        assert response.status_code == 422, response.text

    async def test_refuses_empty_audio(self, client: AsyncClient) -> None:
        speaker = await person(client, "Speaker")

        response = await client.post(
            "/v1/ai/transcribe",
            files={"audio": ("silence.webm", b"", "audio/webm")},
            headers=auth_headers(speaker),
        )

        assert response.status_code == 422, response.text

    async def test_requires_a_signed_in_speaker(self, client: AsyncClient) -> None:
        response = await client.post(
            "/v1/ai/transcribe",
            files={"audio": ("utterance.webm", b"0" * 128, "audio/webm")},
        )

        assert response.status_code == 401, response.text

    async def test_contact_names_are_handed_to_the_recogniser(
        self, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The single biggest lever on proper-name accuracy.

        "Abhilash" is in no general language model. An engine that is never
        told the name returns something that merely rhymes with it, and the
        resolver is then asked to match a word nobody said.
        """
        from toktok.modules.ai_router import router as ai_router
        from toktok.providers.interfaces import Transcript

        seen: dict[str, Any] = {}

        class RecordingAsr:
            name = "recording"

            async def transcribe(
                self,
                audio: bytes,
                *,
                mime_type: str,
                language_hint: str | None = None,
                phrase_hints: list[str] | None = None,
            ) -> Transcript:
                seen["phrase_hints"] = phrase_hints or []
                seen["language_hint"] = language_hint
                seen["mime_type"] = mime_type
                return Transcript(
                    text="send this to Abhilash", language="te-IN", confidence=0.9, duration_ms=1200
                )

        monkeypatch.setattr(ai_router, "get_asr_provider", lambda language=None: RecordingAsr())

        speaker = await person(client, "Speaker")
        await address_book(client, speaker, "Abhilash", "Uday")

        response = await client.post(
            "/v1/ai/transcribe",
            data={"language": "te-IN"},
            files={"audio": ("utterance.webm", b"0" * 512, "audio/webm")},
            headers=auth_headers(speaker),
        )

        assert response.status_code == 200, response.text
        assert set(seen["phrase_hints"]) >= {"Abhilash", "Uday"}
        assert seen["language_hint"] == "te-IN"
        # The codec parameter is stripped: engines want the base type.
        assert seen["mime_type"] == "audio/webm"
        # A real engine is not a stub, and the interface must not say it is.
        assert response.json()["stub"] is False


class TestTheDirectory:
    """Saying a colleague's name reaches them, even without a contact.

    Voice routing used to consider only the speaker's own address book, so a
    registered colleague who had never been messaged was unreachable: the
    resolver reported "closest match scored 0.05" and offered unrelated
    groups while the person sat in the admin dashboard.
    """

    async def test_a_colleague_who_is_not_a_contact_is_found(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        speaker = await register(client, email="speaker@example.com", display_name="Speaker")
        await register(second_device, email="dinesh@example.com", display_name="Dinesh")

        routed = await client.post(
            "/v1/ai/route",
            headers=auth_headers(speaker),
            json={"transcript": "Tell Dinesh the login logic needs finishing", "language": "en-IN"},
        )
        assert routed.status_code == 201, routed.text
        targets = routed.json()["targets"]
        assert [t["spoken"] for t in targets] == ["Dinesh"]
        assert "Dinesh" in [c["display_name"] for c in targets[0]["candidates"]]

    async def test_a_directory_match_is_never_sent_unseen(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Found is the new part. Written to unseen is not.

        The name may match perfectly, but this is somebody the speaker has
        never messaged, and a wrong guess reaches a real colleague at work
        before anyone has looked at it.
        """
        speaker = await register(client, email="speaker@example.com", display_name="Speaker")
        await register(second_device, email="dinesh@example.com", display_name="Dinesh")

        routed = await client.post(
            "/v1/ai/route",
            headers=auth_headers(speaker),
            json={"transcript": "Tell Dinesh the login logic needs finishing", "language": "en-IN"},
        )
        assert routed.json()["requires_confirmation"] is True

    async def test_a_directory_match_can_be_confirmed(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The confirmation has to actually work.

        `confirm_targets` re-checks the chosen id against the candidate set.
        Rebuilt without the spoken names the directory is not consulted, and
        confirming the chooser's own suggestion would be refused.
        """
        speaker = await register(client, email="speaker@example.com", display_name="Speaker")
        dinesh = await register(second_device, email="dinesh@example.com", display_name="Dinesh")

        routed = await client.post(
            "/v1/ai/route",
            headers=auth_headers(speaker),
            json={"transcript": "Tell Dinesh the login logic needs finishing", "language": "en-IN"},
        )
        routing_id = routed.json()["id"]

        sent = await client.post(
            f"/v1/ai/routings/{routing_id}/confirm",
            headers=auth_headers(speaker),
            json={"target_ids": [dinesh["user"]["id"]]},
        )
        assert sent.status_code == 200, sent.text
        assert len(sent.json()["message_ids"]) == 1

    async def test_a_deactivated_colleague_is_not_offered(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """A switched-off account is not a person you can message."""
        speaker = await register(client, email="speaker@example.com", display_name="Speaker")
        gone = await register(second_device, email="dinesh@example.com", display_name="Dinesh")

        async with session_scope() as db:
            user = await db.scalar(select(User).where(User.id == gone["user"]["id"]))
            assert user is not None
            user.is_active = False

        routed = await client.post(
            "/v1/ai/route",
            headers=auth_headers(speaker),
            json={"transcript": "Tell Dinesh the login logic needs finishing", "language": "en-IN"},
        )
        names = [c["display_name"] for t in routed.json()["targets"] for c in t["candidates"]]
        assert "Dinesh" not in names

    async def test_two_colleagues_sharing_a_name_are_not_guessed_between(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The brief's rule, applied to the directory rather than contacts.

        And the thing the picker has to *show*. For anybody who signed up
        with their name in two halves, `display_name` is the first name — so
        two namesakes come back as "Priya" and "Priya", a question asking
        which Priya and answering itself with neither. `full_name` is what
        distinguishes them and so what the picker renders.

        These two register through the legacy single-name path, which keeps
        the name as given rather than renaming anybody on a guess, so their
        display names happen to differ here. The assertion is on `full_name`
        either way, because that is the field the picker reads and the only
        one guaranteed to tell them apart.
        """
        speaker = await register(client, email="speaker@example.com", display_name="Speaker")
        await register(second_device, email="priya.a@example.com", display_name="Priya Sharma")
        await second_device.post(
            "/v1/auth/register",
            json={
                "email": "priya.b@example.com",
                "password": DEFAULT_PASSWORD,
                "display_name": "Priya Nair",
                "platform": "web",
            },
        )

        routed = await client.post(
            "/v1/ai/route",
            headers=auth_headers(speaker),
            json={"transcript": "Tell Priya the release notes are ready", "language": "en-IN"},
        )
        body = routed.json()
        shown = [c["full_name"] for c in body["targets"][0]["candidates"]]
        assert "Priya Sharma" in shown and "Priya Nair" in shown
        assert body["requires_confirmation"] is True
        # And the sentence explaining the question names them properly too.
        assert "Priya Sharma" in body["targets"][0]["reason"]


class TestWhenTheNameMatchesNobody:
    """A dead end is not an answer.

    The dialog asks "who this goes to" and then, when the recogniser mangled
    the name past recognition, showed an empty list and an instruction to
    choose. There was nothing to choose from. Pressing Send reached the
    server and came back as "you cannot send to those recipients", which
    reads as a permissions problem rather than an unfinished form.
    """

    async def test_colleagues_are_offered_when_nothing_matches(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        speaker = await register(client, email="speaker@example.com", display_name="Speaker")
        await register(second_device, email="dinesh@example.com", display_name="Dinesh")

        routed = await client.post(
            "/v1/ai/route",
            headers=auth_headers(speaker),
            json={"transcript": "Tell Bartholomew the deployment is finished", "language": "en-IN"},
        )
        targets = routed.json()["targets"]

        assert routed.status_code == 201, routed.text
        assert targets, "a name was said, so there should be a target to answer"
        assert targets[0]["candidates"], "an empty list is the bug this test exists for"
        assert "Dinesh" in [c["display_name"] for c in targets[0]["candidates"]]

    async def test_the_roster_is_offered_rather_than_chosen_from(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The whole list scores near nothing, which is the honest outcome.

        These people are shown because *somebody* was meant, not because any
        of them matched. The decision must stay unresolved so the interface
        knows not to pre-select one — arming Send with whoever happens to sit
        at the top of a roster is how a message reaches a stranger.
        """
        speaker = await register(client, email="speaker@example.com", display_name="Speaker")
        await register(second_device, email="dinesh@example.com", display_name="Dinesh")

        routed = await client.post(
            "/v1/ai/route",
            headers=auth_headers(speaker),
            json={"transcript": "Tell Bartholomew the deployment is finished", "language": "en-IN"},
        )
        body = routed.json()

        assert body["targets"][0]["decision"] == "unresolved"
        assert body["requires_confirmation"] is True

    async def test_somebody_from_the_roster_can_be_confirmed(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Offering people who cannot then be chosen would be a crueller
        dead end than the empty list."""
        speaker = await register(client, email="speaker@example.com", display_name="Speaker")
        dinesh = await register(second_device, email="dinesh@example.com", display_name="Dinesh")

        routed = await client.post(
            "/v1/ai/route",
            headers=auth_headers(speaker),
            json={"transcript": "Tell Bartholomew the deployment is finished", "language": "en-IN"},
        )
        confirmed = await client.post(
            f"/v1/ai/routings/{routed.json()['id']}/confirm",
            headers=auth_headers(speaker),
            json={"target_ids": [dinesh["user"]["id"]]},
        )

        assert confirmed.status_code == 200, confirmed.text

    async def test_a_lone_user_still_gets_an_honest_empty_answer(self, client: AsyncClient) -> None:
        """There is genuinely nobody. Inventing a roster would be worse."""
        speaker = await register(client, email="speaker@example.com", display_name="Speaker")

        routed = await client.post(
            "/v1/ai/route",
            headers=auth_headers(speaker),
            json={"transcript": "Tell Bartholomew the deployment is finished", "language": "en-IN"},
        )
        targets = routed.json()["targets"]

        assert targets[0]["candidates"] == []
        assert targets[0]["decision"] == "unresolved"


class TestGroupsByTheirCommonName:
    """Nobody says "send this to developer"."""

    async def test_a_group_is_reached_by_how_people_describe_it(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        speaker = await register(client, email="speaker@example.com", display_name="Speaker")
        other = await register(second_device, email="dinesh@example.com", display_name="Dinesh")

        made = await client.post(
            "/v1/groups",
            headers=auth_headers(speaker),
            json={"title": "developer", "member_ids": [other["user"]["id"]]},
        )
        assert made.status_code == 201, made.text

        routed = await client.post(
            "/v1/ai/route",
            headers=auth_headers(speaker),
            json={
                "transcript": "The build is green. Send this to the developer group",
                "language": "en-IN",
            },
        )
        targets = routed.json()["targets"]
        names = [c["display_name"] for c in targets[0]["candidates"]]

        assert routed.status_code == 201, routed.text
        assert "developer" in names, f"the group was not offered; got {names}"

    async def test_a_group_is_still_never_sent_to_unprompted(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """A better name match must not become a licence to broadcast."""
        speaker = await register(client, email="speaker@example.com", display_name="Speaker")
        other = await register(second_device, email="dinesh@example.com", display_name="Dinesh")

        await client.post(
            "/v1/groups",
            headers=auth_headers(speaker),
            json={"title": "developer", "member_ids": [other["user"]["id"]]},
        )
        routed = await client.post(
            "/v1/ai/route",
            headers=auth_headers(speaker),
            json={
                "transcript": "The build is green. Send this to the developer group",
                "language": "en-IN",
            },
        )

        assert routed.json()["requires_confirmation"] is True

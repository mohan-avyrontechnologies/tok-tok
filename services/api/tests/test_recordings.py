"""Recordings, against real storage and a real database.

The model is stubbed; storage is not. What is under test is the part that
is not the model — who may see a recording, what is verified rather than
believed, what survives a half-failure, and whether the audio actually goes
away when the recording does.

The transcript half and the summary half fail separately on purpose, and
two of these tests exist only to pin that: a meeting with a transcript and
no summary is still worth having.
"""

from __future__ import annotations

from typing import Any, ClassVar

import httpx
import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, register
from toktok.core.errors import ProviderError
from toktok.db.models import Obligation, Recording
from toktok.db.session import session_scope
from toktok.modules.obligations.service import ObligationService
from toktok.modules.recordings.service import RecordingService
from toktok.providers.interfaces import StructuredResult
from toktok.providers.registry import get_storage_provider

pytestmark = pytest.mark.integration

# Not real audio: nothing here decodes it. Storage stores bytes and the
# model is stubbed, so what matters is only that it is the right size.
AUDIO = b"\x00\x01\x02\x03" * 512

TRANSCRIPT = (
    "00:00 Speaker 1: Right, where are we with the migration?\n"
    "00:07 Speaker 2: Blocked on the index. I'll have it done by Friday.\n"
    "00:14 Speaker 1: Good. Send the deck before then."
)

A_SUMMARY: dict[str, Any] = {
    "summary": "A short standup about the migration.",
    "key_points": ["The migration is blocked on an index"],
    "action_items": [
        {"what": "Finish the index", "who": "Speaker 2", "due": "Friday"},
        {"what": "Send the deck", "who": "Speaker 2", "due": None},
    ],
}


class FakeLlm:
    """Transcribes and summarises whatever the test says, or fails on cue."""

    name = "fake"

    def __init__(
        self,
        *,
        transcript: str | Exception = TRANSCRIPT,
        summary: dict[str, Any] | Exception | None = None,
    ) -> None:
        self.transcript = transcript
        self.summary = summary if summary is not None else A_SUMMARY

    async def read_audio(self, audio: bytes, **_: Any) -> str:
        if isinstance(self.transcript, Exception):
            raise self.transcript
        return self.transcript

    async def extract(self, **_: Any) -> StructuredResult:
        if isinstance(self.summary, Exception):
            raise self.summary
        return StructuredResult(data=self.summary, model="fake-1", input_tokens=10, output_tokens=5)

    async def embed(self, *args: Any, **kwargs: Any) -> list[list[float]]:
        raise AssertionError("recordings never embed")

    async def read_file(self, *args: Any, **kwargs: Any) -> str:
        raise AssertionError("recordings never read images")


async def a_recording(
    client: AsyncClient,
    session: dict[str, Any],
    *,
    kind: str = "meeting",
    duration_ms: int | None = 21_000,
) -> dict[str, Any]:
    """Start one, put the audio in storage, and attach it."""
    started = await client.post(
        "/v1/recordings",
        json={
            "kind": kind,
            "language": "en-IN",
            "mime_type": "audio/mp4",
            "size_bytes": len(AUDIO),
        },
        headers=auth_headers(session),
    )
    assert started.status_code == 201, started.text
    ticket = started.json()

    async with httpx.AsyncClient(timeout=30) as http:
        upload = await http.post(
            ticket["upload_url"],
            data=ticket["fields"],
            files={"file": ("meeting.m4a", AUDIO, "audio/mp4")},
        )
    assert upload.status_code in (200, 204), upload.text

    attached = await client.post(
        f"/v1/recordings/{ticket['recording']['id']}/attach",
        json={"duration_ms": duration_ms},
        headers=auth_headers(session),
    )
    assert attached.status_code == 200, attached.text
    body: dict[str, Any] = attached.json()
    return body


async def transcribe(recording_id: str, llm: FakeLlm) -> Recording:
    async with session_scope() as db:
        service = RecordingService(db, get_storage_provider(), llm)
        return await service.transcribe(recording_id)


class TestTheHappyPath:
    async def test_a_recording_becomes_a_transcript_and_a_summary(
        self, client: AsyncClient
    ) -> None:
        session = await register(client)
        started = await a_recording(client, session)
        assert started["status"] == "transcribing"

        await transcribe(started["id"], FakeLlm())

        full = await client.get(f"/v1/recordings/{started['id']}", headers=auth_headers(session))
        body = full.json()

        assert body["status"] == "ready"
        assert "migration" in body["transcript"]
        assert body["summary"] == "A short standup about the migration."
        assert body["key_points"] == ["The migration is blocked on an index"]
        assert len(body["action_items"]) == 2

    async def test_the_speakers_are_split_into_turns(self, client: AsyncClient) -> None:
        """So a client can show who said what without parsing prose."""
        session = await register(client)
        started = await a_recording(client, session)
        await transcribe(started["id"], FakeLlm())

        body = (
            await client.get(f"/v1/recordings/{started['id']}", headers=auth_headers(session))
        ).json()

        assert len(body["segments"]) == 3
        assert body["segments"][0]["speaker"] == "Speaker 1"
        assert body["segments"][0]["start"] == "00:00"
        assert "migration" in body["segments"][0]["text"]

    async def test_an_action_item_with_no_stated_deadline_says_so(
        self, client: AsyncClient
    ) -> None:
        """Null rather than a guess. A date nobody said is worse than none."""
        session = await register(client)
        started = await a_recording(client, session)
        await transcribe(started["id"], FakeLlm())

        body = (
            await client.get(f"/v1/recordings/{started['id']}", headers=auth_headers(session))
        ).json()
        deck = next(a for a in body["action_items"] if a["what"] == "Send the deck")

        assert deck["due"] is None


class TestALongRecording:
    """The server half of a meeting somebody put the phone down for.

    The Android client used to derive `duration_ms` from a `setInterval`,
    which the operating system throttles in the background and stops once
    the device sleeps — so a meeting recorded through a locked screen
    arrived claiming to be however long it had been before the screen went
    dark. The client now subtracts two instants instead.

    These pin the other end of that: a duration measured in tens of minutes
    is stored and read back unchanged, and nothing in the pipeline quietly
    treats a long recording as a suspicious one.
    """

    async def test_a_twenty_minute_recording_keeps_its_duration(self, client: AsyncClient) -> None:
        session = await register(client)
        twenty_minutes = 20 * 60 * 1000 + 5_000

        started = await a_recording(client, session, duration_ms=twenty_minutes)
        assert started["duration_ms"] == twenty_minutes

        await transcribe(started["id"], FakeLlm())

        full = await client.get(f"/v1/recordings/{started['id']}", headers=auth_headers(session))
        body = full.json()
        # Still there after the worker has been over it: `transcribe` writes
        # several fields on the same row, and a duration overwritten there
        # would look like the client's bug all over again.
        assert body["duration_ms"] == twenty_minutes
        assert body["status"] == "ready"

    async def test_a_duration_the_audio_does_not_support_is_still_kept(
        self, client: AsyncClient
    ) -> None:
        """Two kilobytes claiming to be an hour is accepted, deliberately.

        The temptation is to cross-check duration against size and reject the
        mismatch. It would be wrong: an hour of near-silence compresses to
        very little, and silence is exactly what a phone face-down on a table
        records for most of a meeting. Refusing it would refuse the real case
        to catch a lie that costs nothing.
        """
        session = await register(client)
        an_hour = 60 * 60 * 1000

        started = await a_recording(client, session, duration_ms=an_hour)

        assert started["status"] == "transcribing"
        assert started["duration_ms"] == an_hour

    async def test_a_recording_with_no_duration_is_allowed(self, client: AsyncClient) -> None:
        """The clock can be unknown without the audio being unusable.

        A recording restored after the app died mid-session has audio and no
        idea how long it ran. The transcript does not need the number.
        """
        session = await register(client)

        started = await a_recording(client, session, duration_ms=None)

        assert started["status"] == "transcribing"
        assert started["duration_ms"] is None


class TestAnImportedCall:
    """A call recording shared in from the phone's own dialer.

    Android does not let an ordinary app near cellular call audio, so the
    phone's dialer records it and the person shares the file into Tok-Tok.
    That arrives at exactly the same three endpoints a meeting uses — the
    only difference in the whole pipeline is the word "call" — and these
    exist because that was true by construction and not by test.

    `duration_ms` is null on purpose: a share sheet does not report how long
    an audio file is, and inventing a number would put a wrong one on screen
    beside a transcript carrying the real timestamps.
    """

    async def test_a_shared_call_gets_the_same_treatment_as_a_meeting(
        self, client: AsyncClient
    ) -> None:
        session = await register(client)

        started = await a_recording(client, session, kind="call", duration_ms=None)
        assert started["kind"] == "call"
        assert started["status"] == "transcribing"

        await transcribe(started["id"], FakeLlm())

        full = await client.get(f"/v1/recordings/{started['id']}", headers=auth_headers(session))
        body = full.json()

        # Everything a meeting gets: the transcript, the speakers told apart,
        # what it was about, what mattered, and what somebody agreed to do.
        assert body["status"] == "ready"
        assert body["kind"] == "call"
        assert "migration" in body["transcript"]
        assert {segment["speaker"] for segment in body["segments"]} == {
            "Speaker 1",
            "Speaker 2",
        }
        assert body["summary"]
        assert body["key_points"]
        assert len(body["action_items"]) == 2
        assert body["duration_ms"] is None

    async def test_an_imported_call_keeps_the_name_it_was_given(self, client: AsyncClient) -> None:
        """The filename carried who and when; the import passes it through.

        A call named "Meeting - 29 Nov, 2:14 pm" by the server's own default
        would throw away the one piece of context the phone supplied.
        """
        session = await register(client)

        started = await client.post(
            "/v1/recordings",
            json={
                "kind": "call",
                "title": "Priya 251129 143512",
                "language": "en-IN",
                "mime_type": "audio/mp4",
                "size_bytes": len(AUDIO),
            },
            headers=auth_headers(session),
        )

        assert started.status_code == 201, started.text
        assert started.json()["recording"]["title"] == "Priya 251129 143512"

    async def test_calls_can_be_listed_apart_from_meetings(self, client: AsyncClient) -> None:
        """What the Calls filter on both clients actually asks for."""
        session = await register(client)
        meeting = await a_recording(client, session, kind="meeting")
        call = await a_recording(client, session, kind="call")

        listed = await client.get("/v1/recordings?kind=call", headers=auth_headers(session))

        ids = [row["id"] for row in listed.json()["recordings"]]
        assert ids == [call["id"]]
        assert meeting["id"] not in ids

    async def test_a_format_the_transcriber_cannot_read_is_refused_at_the_door(
        self, client: AsyncClient
    ) -> None:
        """AMR, which is what several OEM dialers actually save.

        The client refuses this before uploading so the person gets a sentence
        about their recorder rather than a failed transcription. This is the
        backstop under that, and the reason the client's copy of the allowlist
        is a convenience rather than the gate.
        """
        session = await register(client)

        started = await client.post(
            "/v1/recordings",
            json={
                "kind": "call",
                "language": "en-IN",
                "mime_type": "audio/amr",
                "size_bytes": len(AUDIO),
            },
            headers=auth_headers(session),
        )

        assert started.status_code == 422, started.text
        assert "audio/amr" in started.text


class TestReadingItAgain:
    """The two states where audio exists and nothing will ever read it.

    They look like different bugs and are the same one. A `failed` recording
    failed for a reason belonging to the provider — busy, wrong model name,
    a 5xx — none of which is a property of the bytes. A `pending` recording
    is what upload-then-register leaves behind when only the first half
    happens: the audio is in storage, playable, and no job was ever queued.

    Both are answered by asking storage rather than believing the status.
    """

    async def test_a_failed_reading_can_be_run_again(self, client: AsyncClient) -> None:
        session = await register(client)
        started = await a_recording(client, session)

        # Gemini was busy.
        await transcribe(started["id"], FakeLlm(transcript=ProviderError("Gemini is busy.")))
        failed = await client.get(f"/v1/recordings/{started['id']}", headers=auth_headers(session))
        assert failed.json()["status"] == "failed"

        again = await client.post(
            f"/v1/recordings/{started['id']}/retry", headers=auth_headers(session)
        )
        assert again.status_code == 200, again.text
        assert again.json()["status"] == "transcribing"
        # The old sentence described a run that is no longer the current one.
        assert again.json()["error"] is None

        await transcribe(started["id"], FakeLlm())

        full = await client.get(f"/v1/recordings/{started['id']}", headers=auth_headers(session))
        body = full.json()
        assert body["status"] == "ready"
        assert "migration" in body["transcript"]
        assert body["summary"]

    async def test_a_recording_stranded_at_pending_is_rescued(self, client: AsyncClient) -> None:
        """Upload landed, attach never did.

        The app was killed between the two, or the token expired, or the
        network dropped. Storage has the bytes; the row says `pending` and
        no job was ever queued. Without this the recording is unreachable
        for ever while being perfectly intact.
        """
        session = await register(client)
        started = await client.post(
            "/v1/recordings",
            json={
                "kind": "meeting",
                "language": "en-IN",
                "mime_type": "audio/mp4",
                "size_bytes": len(AUDIO),
            },
            headers=auth_headers(session),
        )
        ticket = started.json()
        recording_id = ticket["recording"]["id"]

        async with httpx.AsyncClient(timeout=30) as http:
            upload = await http.post(
                ticket["upload_url"],
                data=ticket["fields"],
                files={"file": ("meeting.m4a", AUDIO, "audio/mp4")},
            )
        assert upload.status_code in (200, 204)

        # Deliberately no /attach — this is the crash.
        stranded = await client.get(f"/v1/recordings/{recording_id}", headers=auth_headers(session))
        assert stranded.json()["status"] == "pending"

        rescued = await client.post(
            f"/v1/recordings/{recording_id}/retry", headers=auth_headers(session)
        )
        assert rescued.status_code == 200, rescued.text
        assert rescued.json()["status"] == "transcribing"
        # Confirmed from storage, which a pending row never had done for it.
        assert rescued.json()["size_bytes"] == len(AUDIO)

        await transcribe(recording_id, FakeLlm())

        full = await client.get(f"/v1/recordings/{recording_id}", headers=auth_headers(session))
        assert full.json()["status"] == "ready"

    async def test_a_recording_whose_upload_never_landed_is_refused(
        self, client: AsyncClient
    ) -> None:
        """Told plainly, rather than queued and failed again a minute later.

        Same answer, told slowly, having spent a worker to say it.
        """
        session = await register(client)
        started = await client.post(
            "/v1/recordings",
            json={
                "kind": "meeting",
                "language": "en-IN",
                "mime_type": "audio/mp4",
                "size_bytes": len(AUDIO),
            },
            headers=auth_headers(session),
        )
        recording_id = started.json()["recording"]["id"]

        refused = await client.post(
            f"/v1/recordings/{recording_id}/retry", headers=auth_headers(session)
        )

        assert refused.status_code == 422, refused.text
        assert "never finished uploading" in refused.text

    async def test_a_stuck_transcribing_row_can_be_rescued(self, client: AsyncClient) -> None:
        """A worker that died mid-job.

        Refusing here would make `transcribing` the one state with no way
        out, which is the state a crashed worker leaves behind. A duplicated
        model call costs money; an unrecoverable recording costs the
        recording.
        """
        session = await register(client)
        started = await a_recording(client, session)
        assert started["status"] == "transcribing"

        again = await client.post(
            f"/v1/recordings/{started['id']}/retry", headers=auth_headers(session)
        )

        assert again.status_code == 200, again.text
        assert again.json()["status"] == "transcribing"

    async def test_somebody_else_cannot_retry_your_recording(self, client: AsyncClient) -> None:
        session = await register(client)
        started = await a_recording(client, session)
        intruder = await register(client, email="intruder-retry@example.com")

        answer = await client.post(
            f"/v1/recordings/{started['id']}/retry", headers=auth_headers(intruder)
        )

        # Not 403: confirming a recording with this id exists is itself a leak.
        assert answer.status_code == 404


class TestHalfFailures:
    async def test_a_failed_summary_keeps_the_transcript(self, client: AsyncClient) -> None:
        """The reason the two calls are separate. A meeting with a
        transcript and no summary is still worth having, and calling it
        'failed' would hide it behind an error."""
        session = await register(client)
        started = await a_recording(client, session)

        await transcribe(started["id"], FakeLlm(summary=ProviderError("gemini is busy")))

        body = (
            await client.get(f"/v1/recordings/{started['id']}", headers=auth_headers(session))
        ).json()

        assert body["status"] == "ready"
        assert "migration" in body["transcript"]
        assert body["summary"] is None
        assert "transcript is here" in body["error"]

    async def test_a_failed_transcript_is_a_failure_with_its_audio_intact(
        self, client: AsyncClient
    ) -> None:
        """So it can be retried rather than silently lost."""
        session = await register(client)
        started = await a_recording(client, session)

        await transcribe(started["id"], FakeLlm(transcript=ProviderError("gemini is busy")))

        body = (
            await client.get(f"/v1/recordings/{started['id']}", headers=auth_headers(session))
        ).json()

        assert body["status"] == "failed"
        assert body["error"]
        # The audio is still there — the link still resolves.
        link = await client.get(
            f"/v1/recordings/{started['id']}/audio", headers=auth_headers(session)
        )
        assert link.status_code == 200


class TestWhatIsRefused:
    async def test_a_format_nothing_can_read_is_refused_by_name(self, client: AsyncClient) -> None:
        session = await register(client)
        response = await client.post(
            "/v1/recordings",
            json={"mime_type": "video/mp4", "size_bytes": 1000},
            headers=auth_headers(session),
        )

        assert response.status_code == 422
        assert "video/mp4" in response.text

    async def test_too_long_says_it_is_the_length(self, client: AsyncClient) -> None:
        """Somebody who recorded a two-hour meeting needs to know the limit
        is the meeting, not the file."""
        session = await register(client)
        response = await client.post(
            "/v1/recordings",
            json={"mime_type": "audio/mp4", "size_bytes": 50 * 1024 * 1024},
            headers=auth_headers(session),
        )

        assert response.status_code == 422
        assert "hour" in response.text

    async def test_attaching_audio_that_was_never_uploaded_is_refused(
        self, client: AsyncClient
    ) -> None:
        session = await register(client)
        started = await client.post(
            "/v1/recordings",
            json={"mime_type": "audio/mp4", "size_bytes": len(AUDIO)},
            headers=auth_headers(session),
        )

        attached = await client.post(
            f"/v1/recordings/{started.json()['recording']['id']}/attach",
            json={},
            headers=auth_headers(session),
        )

        assert attached.status_code == 422


class TestItIsPrivate:
    async def test_somebody_elses_recording_does_not_exist(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        owner = await register(client, email="owner@example.com", display_name="Owner")
        intruder = await register(second_device, email="other@example.com", display_name="Other")
        started = await a_recording(client, owner)

        for path in ("", "/audio"):
            response = await second_device.get(
                f"/v1/recordings/{started['id']}{path}", headers=auth_headers(intruder)
            )
            # 404 rather than 403: confirming it exists is itself a leak.
            assert response.status_code == 404, path

    async def test_a_listing_holds_only_your_own(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        owner = await register(client, email="owner@example.com", display_name="Owner")
        other = await register(second_device, email="other@example.com", display_name="Other")
        await a_recording(client, owner)

        listing = await second_device.get("/v1/recordings", headers=auth_headers(other))

        assert listing.json()["recordings"] == []


class TestDeleting:
    async def test_the_audio_goes_with_the_recording(self, client: AsyncClient) -> None:
        """A row deleted while its audio survives is a file nobody can
        reach and nobody can delete, billed for ever."""
        session = await register(client)
        started = await a_recording(client, session)

        async with session_scope() as db:
            row = await db.get(Recording, started["id"])
            assert row is not None
            storage_key = row.storage_key
        assert storage_key is not None

        storage = get_storage_provider()
        assert await storage.head_object(storage_key=storage_key) is not None

        deleted = await client.delete(
            f"/v1/recordings/{started['id']}", headers=auth_headers(session)
        )
        assert deleted.status_code == 204

        assert await storage.head_object(storage_key=storage_key) is None


class TestRenaming:
    async def test_a_recording_starts_with_a_date_and_can_be_renamed(
        self, client: AsyncClient
    ) -> None:
        """Nobody names a meeting before it happens."""
        session = await register(client)
        started = await a_recording(client, session)
        assert "Meeting" in started["title"]

        renamed = await client.patch(
            f"/v1/recordings/{started['id']}",
            json={"title": "Migration standup"},
            headers=auth_headers(session),
        )

        assert renamed.json()["title"] == "Migration standup"


class TestSplittingATranscript:
    """The shapes a diarised transcript actually arrives in.

    The first of these is the exact text Gemini returned in production, and
    it is here because the original pattern did not match it: the timestamp
    comes back as "[ 00:04 ]" with spaces inside the brackets, and a pattern
    demanding the digits immediately after "[" matched none of it.

    The failure was quiet by design — every line fell to the unlabelled
    fallback — so the transcript was perfect and the speakers had silently
    vanished. It read as the model failing to diarise when the model had
    done it flawlessly.
    """

    def test_the_format_production_returns(self) -> None:
        from toktok.modules.recordings.service import _as_segments

        segments = _as_segments(
            "[ 00:00 ] Speaker 1: Right. Where are we with the database migration?\n"
            "[ 00:04 ] Speaker 2: It is blocked on the index rebuild.\n"
            "[ 00:09 ] Speaker 1: Good. Can you send the slide deck?"
        )

        assert [s["speaker"] for s in segments] == ["Speaker 1", "Speaker 2", "Speaker 1"]
        assert [s["start"] for s in segments] == ["00:00", "00:04", "00:09"]
        assert segments[1]["text"].startswith("It is blocked")

    def test_the_format_without_brackets(self) -> None:
        from toktok.modules.recordings.service import _as_segments

        segments = _as_segments("00:12 Speaker 2: Yes, tomorrow morning.")

        assert segments[0]["speaker"] == "Speaker 2"
        assert segments[0]["start"] == "00:12"

    def test_the_speaker_first_format(self) -> None:
        from toktok.modules.recordings.service import _as_segments

        segments = _as_segments("Speaker 1 [00:30]: One more thing.")

        assert segments[0]["speaker"] == "Speaker 1"
        assert segments[0]["start"] == "00:30"

    def test_an_hour_long_timestamp(self) -> None:
        """A long meeting rolls past sixty minutes."""
        from toktok.modules.recordings.service import _as_segments

        segments = _as_segments("[ 01:05:20 ] Speaker 1: Still here.")

        assert segments[0]["start"] == "01:05:20"

    def test_a_line_that_matches_nothing_keeps_its_words(self) -> None:
        """Losing a sentence to a regex is worse than an unlabelled one."""
        from toktok.modules.recordings.service import _as_segments

        segments = _as_segments("An aside with no speaker or time at all.")

        assert len(segments) == 1
        assert segments[0]["speaker"] == ""
        assert segments[0]["text"] == "An aside with no speaker or time at all."


class TestTheTranscriptFollowsTheChip:
    """A Telugu conversation recorded with the English chip selected.

    The case from the field, in full. The chip decides what the summary is
    *written* in; it says nothing about what anybody said. Asking for English
    used to be a no-op here — the row already said `en-IN`, so `translate`
    returned early — which left the transcript as the one thing on the screen
    the reader could not read and nothing would translate.
    """

    SPOKEN_TELUGU: ClassVar[dict[str, Any]] = {
        **A_SUMMARY,
        "spoken_language": "te-IN",
    }

    async def test_the_spoken_language_is_recorded_separately(
        self, client: AsyncClient
    ) -> None:
        session = await register(client, email="chip@example.com", display_name="Chip")
        recording = await a_recording(client, session)

        await transcribe(recording["id"], FakeLlm(summary=self.SPOKEN_TELUGU))

        detail = await client.get(
            f"/v1/recordings/{recording['id']}", headers=auth_headers(session)
        )
        body = detail.json()
        # What was asked for, and what was heard. Two fields because they are
        # two answers.
        assert body["language"] == "en-IN"
        assert body["spoken_language"] == "te-IN"

    async def test_english_translates_the_transcript_even_though_the_summary_is_english(
        self, client: AsyncClient
    ) -> None:
        session = await register(client, email="chip2@example.com", display_name="Chip")
        recording = await a_recording(client, session)
        await transcribe(recording["id"], FakeLlm(summary=self.SPOKEN_TELUGU))

        # The translated turns the model returns. One per turn, which is the
        # alignment `_translate_segments` refuses to proceed without.
        turns = ["Where are we with the migration?", "Blocked on the index.", "Send the deck."]
        async with session_scope() as db:
            service = RecordingService(
                db, get_storage_provider(), FakeLlm(summary={"segments": turns})
            )
            await service.translate(
                owner_id=session["user"]["id"], recording_id=recording["id"], language="en-IN"
            )

        detail = await client.get(
            f"/v1/recordings/{recording['id']}", headers=auth_headers(session)
        )
        english = detail.json()["translations"]["en-IN"]
        assert [turn["text"] for turn in english["segments"]] == turns
        # The summary is copied, not translated into the language it is
        # already in — a second judgement of the same meeting would quietly
        # disagree with the first.
        assert english["summary"] == A_SUMMARY["summary"]
        assert english["key_points"] == A_SUMMARY["key_points"]

    async def test_a_recording_in_the_language_it_is_read_in_costs_nothing(
        self, client: AsyncClient
    ) -> None:
        """The common case stays free.

        An English conversation read in English has nothing to translate, and
        must not spend a model call discovering that.
        """
        session = await register(client, email="chip3@example.com", display_name="Chip")
        recording = await a_recording(client, session)
        await transcribe(
            recording["id"], FakeLlm(summary={**A_SUMMARY, "spoken_language": "en-IN"})
        )

        async with session_scope() as db:
            service = RecordingService(db, get_storage_provider(), _RefusingLlm())
            await service.translate(
                owner_id=session["user"]["id"], recording_id=recording["id"], language="en-IN"
            )

        detail = await client.get(
            f"/v1/recordings/{recording['id']}", headers=auth_headers(session)
        )
        assert detail.json()["translations"] == {}

    async def test_an_unknown_spoken_language_does_not_block_the_transcript(
        self, client: AsyncClient
    ) -> None:
        """Null means nobody asked, so the door stays open.

        Every recording read before `spoken_language` existed has null. The
        server will translate the transcript if asked; what it will not do is
        assume null means "the same", which is the assumption that produced
        the bug.
        """
        session = await register(client, email="chip4@example.com", display_name="Chip")
        recording = await a_recording(client, session)
        await transcribe(recording["id"], FakeLlm())  # no spoken_language in the summary

        async with session_scope() as db:
            row = await db.get(Recording, recording["id"])
            assert row is not None
            # Stays null. Defaulting to the chip would write down the
            # assumption this field exists to stop making, and would mean the
            # column is never null for anybody to notice.
            assert row.spoken_language is None

        # And the transcript can still be translated on request, because
        # unknown is not agreement.
        turns = ["one", "two", "three"]
        async with session_scope() as db:
            service = RecordingService(
                db, get_storage_provider(), FakeLlm(summary={"segments": turns})
            )
            await service.translate(
                owner_id=session["user"]["id"], recording_id=recording["id"], language="en-IN"
            )

        detail = await client.get(
            f"/v1/recordings/{recording['id']}", headers=auth_headers(session)
        )
        assert [t["text"] for t in detail.json()["translations"]["en-IN"]["segments"]] == turns


class TestReadingItAgainReplacesTheTranscript:
    async def test_it_clears_the_translations_of_the_old_transcript(
        self, client: AsyncClient
    ) -> None:
        """Otherwise the bad reading outlives its replacement.

        The clients prefer a translated transcript to the original, so a
        cached translation of a transcript that is being replaced would stay
        on screen for ever — with the fresh, correct transcript underneath it,
        unseen.
        """
        session = await register(client, email="again@example.com", display_name="Again")
        recording = await a_recording(client, session)
        await transcribe(recording["id"], FakeLlm())
        async with session_scope() as db:
            service = RecordingService(
                db, get_storage_provider(), FakeLlm(summary={"segments": ["a", "b", "c"]})
            )
            await service.translate(
                owner_id=session["user"]["id"], recording_id=recording["id"], language="te-IN"
            )

        retried = await client.post(
            f"/v1/recordings/{recording['id']}/retry", headers=auth_headers(session)
        )

        assert retried.status_code == 200, retried.text
        async with session_scope() as db:
            row = await db.get(Recording, recording["id"])
            assert row is not None
            assert row.translations == {}
            assert row.spoken_language is None
            assert row.status == "transcribing"


class _RefusingLlm:
    """Fails if anything calls it. For proving a path costs no model call."""

    name = "refusing"

    async def extract(self, **_: Any) -> StructuredResult:
        raise AssertionError("nothing should be translated here")

    async def read_audio(self, *args: Any, **kwargs: Any) -> str:
        raise AssertionError("nothing should be transcribed here")

    async def embed(self, *args: Any, **kwargs: Any) -> list[list[float]]:
        raise AssertionError("no")

    async def read_file(self, *args: Any, **kwargs: Any) -> str:
        raise AssertionError("no")


class TestEverythingWrittenFollowsTheChip:
    """Summary, points, action items and tracked task titles. All of them.

    The partial version of this shipped and was worse than none, because it
    looked right at a glance: an English chip gave an English summary and
    English key points above an action item reading
    "ఒక థమ్స్ అప్ తీసుకోరావాలి", and a "Being tracked" row saying the
    same. The one line that mattered was the one line the reader could not
    read.

    Two reasons, in two places. The model writes the summary in the chip's
    language because it is told to, but an action item's `what` is the
    commitment *as it was said* — the right thing to extract and the wrong
    thing to leave on screen. And the tracked titles come from the obligation
    rows, which no translation bundle covered at all.
    """

    SPOKEN_TELUGU: ClassVar[dict[str, Any]] = {
        "summary": "Somebody was asked to bring a Thums Up.",
        "key_points": ["A Thums Up is wanted"],
        "action_items": [
            {"what": "ఒక థమ్స్ అప్ తీసుకోరావాలి", "who": "Sharath", "due": None}
        ],
        "spoken_language": "te-IN",
    }

    async def test_the_action_items_are_translated_into_the_chip(
        self, client: AsyncClient
    ) -> None:
        session = await register(client, email="chip5@example.com", display_name="Chip")
        recording = await a_recording(client, session)
        await transcribe(recording["id"], FakeLlm(summary=self.SPOKEN_TELUGU))

        async with session_scope() as db:
            service = RecordingService(
                db,
                get_storage_provider(),
                FakeLlm(
                    summary={"action_items": [{"what": "Bring a Thums Up", "who": "Sharath"}]}
                ),
            )
            await service.translate(
                owner_id=session["user"]["id"], recording_id=recording["id"], language="en-IN"
            )

        detail = await client.get(
            f"/v1/recordings/{recording['id']}", headers=auth_headers(session)
        )
        english = detail.json()["translations"]["en-IN"]
        assert english["action_items"][0]["what"] == "Bring a Thums Up"
        # The summary is copied, not re-judged: it was already English.
        assert english["summary"] == self.SPOKEN_TELUGU["summary"]

    async def test_the_decisions_on_an_item_are_not_re_judged(
        self, client: AsyncClient
    ) -> None:
        """Only the prose is translated.

        `importance` decides whether a reminder may override somebody's quiet
        hours and `due_at` decides when it fires. A model asked to repeat
        either has a chance to change it, and a changed importance is a
        notification at three in the morning about a soft drink.
        """
        session = await register(client, email="chip6@example.com", display_name="Chip")
        recording = await a_recording(client, session)
        await transcribe(
            recording["id"],
            FakeLlm(
                summary={
                    **self.SPOKEN_TELUGU,
                    "action_items": [
                        {
                            "what": "మందులు తీసుకోవాలి",
                            "who": "Sharath",
                            "due": "రాత్రి",
                            "due_at": "2026-10-22T18:00:00Z",
                            "importance": "medical",
                            "for_me": True,
                        }
                    ],
                }
            ),
        )

        async with session_scope() as db:
            service = RecordingService(
                db,
                get_storage_provider(),
                # A translation that also tries to downgrade the importance
                # and move the deadline. Neither is a field it was asked for.
                FakeLlm(
                    summary={
                        "action_items": [
                            {
                                "what": "Take the medicines",
                                "who": "Sharath",
                                "due": "tonight",
                                "importance": "normal",
                                "due_at": "2027-01-01T00:00:00Z",
                            }
                        ]
                    }
                ),
            )
            await service.translate(
                owner_id=session["user"]["id"], recording_id=recording["id"], language="en-IN"
            )

        detail = await client.get(
            f"/v1/recordings/{recording['id']}", headers=auth_headers(session)
        )
        item = detail.json()["translations"]["en-IN"]["action_items"][0]
        assert item["what"] == "Take the medicines"
        assert item["importance"] == "medical"
        assert item["due_at"] == "2026-10-22T18:00:00Z"

    async def test_nothing_is_translated_into_the_language_it_was_spoken_in(
        self, client: AsyncClient
    ) -> None:
        """And this is the header that gave it away.

        A Telugu conversation recorded under the English chip, read in
        Telugu, used to be translated *into Telugu* — the comparison was
        against `recording.language`, which was English. The round trip
        produced a bundle whose `segments` exist, and `segments` existing is
        what tells the clients that the transcript on screen is a rendering.
        So the Telugu transcript announced itself as a Telugu translation of
        itself.
        """
        session = await register(client, email="chip7@example.com", display_name="Chip")
        recording = await a_recording(client, session)
        await transcribe(recording["id"], FakeLlm(summary=self.SPOKEN_TELUGU))

        async with session_scope() as db:
            service = RecordingService(db, get_storage_provider(), _RefusingLlm())
            await service.translate(
                owner_id=session["user"]["id"], recording_id=recording["id"], language="te-IN"
            )

        detail = await client.get(
            f"/v1/recordings/{recording['id']}", headers=auth_headers(session)
        )
        # Nothing stored, and nothing spent finding that out.
        assert "te-IN" not in detail.json()["translations"]

    async def test_the_tracked_task_titles_follow_the_chip(self, client: AsyncClient) -> None:
        """The roster reads obligation rows, so it needs its own map.

        Keyed by id rather than by position: the roster and the action items
        are two different lists, and a task can be dismissed or deleted
        between the two being read.
        """
        session = await register(client, email="chip8@example.com", display_name="Chip")
        recording = await a_recording(client, session)
        await transcribe(recording["id"], FakeLlm(summary=self.SPOKEN_TELUGU))

        async with session_scope() as db:
            created = await ObligationService(db).create(
                kind="promise",
                owner_id=session["user"]["id"],
                assigner_id=None,
                task="ఒక థమ్స్ అప్ తీసుకోరావాలి",
                source_kind="recording",
                source_id=recording["id"],
                deadline_at=None,
                deadline_text=None,
                evidence="asked for a Thums Up",
                confidence=0.9,
                suggested=True,
            )
            assert created is not None
            task_id = created.id

        async with session_scope() as db:
            service = RecordingService(
                db,
                get_storage_provider(),
                FakeLlm(summary={"segments": ["Bring a Thums Up"]}),
            )
            await service.translate(
                owner_id=session["user"]["id"], recording_id=recording["id"], language="en-IN"
            )

        detail = await client.get(
            f"/v1/recordings/{recording['id']}", headers=auth_headers(session)
        )
        tasks = detail.json()["translations"]["en-IN"]["tasks"]
        assert tasks == {task_id: "Bring a Thums Up"}

        # The row itself is untouched. What somebody said they would do, in
        # the language they said it in, is the record.
        async with session_scope() as db:
            row = await db.get(Obligation, task_id)
            assert row is not None
            assert row.task.startswith("ఒక")

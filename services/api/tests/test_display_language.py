"""Everything on screen is in the language the chip asked for.

Four bugs arrived together and all four were the same mistake: a *request*
about language being read as a *fact*.

`recording.language` is the chip somebody tapped before they started talking.
`spoken_language` is a model's opinion about audio. The extraction prompt
asking for English is a request. None of the three had ever been checked
against what actually came back, so a Telugu conversation under the English
chip produced a Hindi summary, stored as English, which nothing would
translate because the row already "was" English — and switching chips changed
nothing, under any chip.

These pin the rule that replaces all of that: **the text is checked against
the script it is written in**, and the script is the one thing here that can
be settled without asking anybody.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, register
from tests.fake_llm import FakeLlmBase
from tests.test_recordings import AUDIO, a_recording
from toktok.core import scripts
from toktok.db.models import Recording
from toktok.db.session import session_scope
from toktok.modules.recordings.service import RecordingService
from toktok.providers.interfaces import StructuredResult
from toktok.providers.registry import get_storage_provider

pytestmark = pytest.mark.integration

TELUGU_TRANSCRIPT = (
    "00:00 Speaker 1: రాహుల్, శుక్రవారం నాటికి డెక్ పంపుతారా?\n00:06 Speaker 2: అవును, పంపుతాను."
)

#: What the model actually did: answered in Hindi under the English chip.
HINDI_READING: dict[str, Any] = {
    "summary": "राहुल शुक्रवार तक डेक भेजेंगे।",
    "key_points": ["डेक शुक्रवार तक भेजना है"],
    "action_items": [{"what": "डेक भेजना", "who": "राहुल", "due": "शुक्रवार"}],
    "spoken_language": "hi-IN",
}

#: What the Hindi chip produced: Hindi words in Latin letters.
ROMANISED_READING: dict[str, Any] = {
    "summary": "Rahul is Friday tak deck bhejenge.",
    "key_points": ["Deck Friday tak bhejna hai"],
    "action_items": [{"what": "Deck bhejna", "who": "Rahul", "due": "is Friday"}],
    "spoken_language": "te-IN",
}

#: An English reading with the names left in Telugu — the third bug.
MIXED_READING: dict[str, Any] = {
    "summary": "రాహుల్ will send the deck by Friday.",
    "key_points": ["The deck is due on Friday"],
    "action_items": [{"what": "Give ₹2000 to దినేశ", "who": "శారథ్", "due": "This Friday"}],
    "spoken_language": "te-IN",
}

ENGLISH_READING: dict[str, Any] = {
    "summary": "Rahul will send the deck by Friday.",
    "key_points": ["The deck is due on Friday"],
    "action_items": [{"what": "Send the deck", "who": "Rahul", "due": "Friday"}],
    "spoken_language": "te-IN",
}

DEVANAGARI_READING: dict[str, Any] = {
    "summary": "राहुल शुक्रवार तक डेक भेजेंगे।",
    "key_points": ["डेक शुक्रवार तक भेजना है"],
    "action_items": [{"what": "डेक भेजना", "who": "राहुल", "due": "इस शुक्रवार"}],
    "spoken_language": "te-IN",
}


class ScriptedLlm(FakeLlmBase):
    """Transcribes once, then answers each `extract` from a queue.

    A queue rather than one fixed answer, because the repair is a *second*
    model call and the whole point is that it returns something different
    from the first. A stub that answered identically every time could not
    tell a working repair from a broken one.
    """

    name = "scripted"

    def __init__(self, transcript: str, readings: list[dict[str, Any]]) -> None:
        self.transcript = transcript
        self.readings = list(readings)
        self.calls = 0

    async def read_audio(self, audio: bytes, **_: Any) -> str:
        return self.transcript

    async def extract(self, **_: Any) -> StructuredResult:
        self.calls += 1
        data = self.readings.pop(0) if self.readings else {}
        return StructuredResult(data=data, model="scripted", input_tokens=1, output_tokens=1)

    async def embed(self, *args: Any, **kwargs: Any) -> list[list[float]]:
        raise AssertionError("not used")

    async def read_file(self, *args: Any, **kwargs: Any) -> str:
        raise AssertionError("not used")


async def read_with(
    client: AsyncClient,
    session: dict[str, Any],
    *,
    language: str,
    readings: list[dict[str, Any]],
    transcript: str = TELUGU_TRANSCRIPT,
) -> Recording:
    started = await client.post(
        "/v1/recordings",
        json={
            "kind": "meeting",
            "language": language,
            "mime_type": "audio/mp4",
            "size_bytes": len(AUDIO),
        },
        headers=auth_headers(session),
    )
    assert started.status_code == 201, started.text
    recording_id = started.json()["recording"]["id"]

    import httpx

    ticket = started.json()
    async with httpx.AsyncClient(timeout=30) as http:
        upload = await http.post(
            ticket["upload_url"],
            data=ticket["fields"],
            files={"file": ("meeting.m4a", AUDIO, "audio/mp4")},
        )
    assert upload.status_code in (200, 204), upload.text
    attached = await client.post(
        f"/v1/recordings/{recording_id}/attach",
        json={"duration_ms": 21_000},
        headers=auth_headers(session),
    )
    assert attached.status_code == 200, attached.text

    async with session_scope() as db:
        service = RecordingService(db, get_storage_provider(), ScriptedLlm(transcript, readings))
        return await service.transcribe(recording_id)


def every_written_field(recording: Recording) -> list[str]:
    """Everything on the screen that is prose, as one list.

    The assertion the reported bugs needed. Checking only the summary would
    have passed every one of them: the summary was the field that looked
    right while an action item underneath it was in another script.
    """
    fields = [recording.summary or ""]
    fields += [str(point) for point in recording.key_points or []]
    for item in recording.action_items or []:
        fields += [str(item.get(key) or "") for key in ("what", "who", "due")]
    return [field for field in fields if field.strip()]


class TestTheChipDecidesEveryField:
    async def test_an_english_chip_that_produced_hindi_is_repaired(
        self, client: AsyncClient
    ) -> None:
        """The first reported bug, end to end.

        A Telugu conversation, the English chip, and a model that answered in
        Hindi. Nothing had ever checked, so the Hindi was stored as the
        English reading.
        """
        session = await register(client, email="dl1@example.com")

        recording = await read_with(
            client,
            session,
            language="en-IN",
            readings=[HINDI_READING, ENGLISH_READING],
        )

        assert recording.summary == ENGLISH_READING["summary"]
        for field in every_written_field(recording):
            assert not scripts.is_mixed(field, expected=scripts.LATIN), field

    async def test_a_hindi_chip_that_produced_latin_is_repaired(self, client: AsyncClient) -> None:
        """The second reported bug. Romanised Hindi is not Hindi on screen.

        "Rahul ko is Friday ko..." is readable to somebody who already speaks
        Hindi *and* reads Latin. The person chose Devanagari.
        """
        session = await register(client, email="dl2@example.com")

        recording = await read_with(
            client,
            session,
            language="hi-IN",
            readings=[ROMANISED_READING, DEVANAGARI_READING],
        )

        assert scripts.script_of(recording.summary) == scripts.DEVANAGARI
        for field in every_written_field(recording):
            assert not scripts.is_mixed(field, expected=scripts.DEVANAGARI), field

    async def test_a_telugu_name_in_an_english_reading_is_repaired(
        self, client: AsyncClient
    ) -> None:
        """The third reported bug: one field, two scripts.

        "Give ₹2000 to దినేశ" and "శారథ్ · This Friday" were on an English
        screen. The summary looked fine, which is why checking only the
        summary would not have caught it.
        """
        session = await register(client, email="dl3@example.com")

        recording = await read_with(
            client,
            session,
            language="en-IN",
            readings=[MIXED_READING, ENGLISH_READING],
        )

        for field in every_written_field(recording):
            assert not scripts.is_mixed(field, expected=scripts.LATIN), field

    async def test_a_reading_already_in_the_right_script_costs_nothing(
        self, client: AsyncClient
    ) -> None:
        # The repair is a second model call, so it must fire only when the
        # first call disobeyed. One call for the transcript, one for the
        # reading, and no third.
        session = await register(client, email="dl4@example.com")
        llm = ScriptedLlm(TELUGU_TRANSCRIPT, [ENGLISH_READING])

        started = await a_recording(client, session)
        async with session_scope() as db:
            await RecordingService(db, get_storage_provider(), llm).transcribe(started["id"])

        assert llm.calls == 1

    async def test_an_amount_is_not_mistaken_for_another_script(self, client: AsyncClient) -> None:
        # "₹2,000" has no letters in it. A check that counted the rupee sign
        # would repair every reading in the app, for ever.
        session = await register(client, email="dl5@example.com")
        reading = {**ENGLISH_READING, "key_points": ["₹2,000 · 2026-10-23"]}
        llm = ScriptedLlm(TELUGU_TRANSCRIPT, [reading])

        started = await a_recording(client, session)
        async with session_scope() as db:
            await RecordingService(db, get_storage_provider(), llm).transcribe(started["id"])

        assert llm.calls == 1


class TestTheDetectedLanguageIsChecked:
    async def test_telugu_speech_reported_as_hindi_is_refused(self, client: AsyncClient) -> None:
        """The root of the first bug, and the cheapest check in the set.

        The model said `hi-IN`. The transcript it had just written was in
        Telugu characters. One of those is evidence.

        Dropped to null rather than corrected to `te-IN`: null means "nobody
        knows", which is honest, and inferring a language from a script would
        get Hindi and Marathi the wrong way round at the first opportunity.
        """
        session = await register(client, email="dl6@example.com")

        recording = await read_with(
            client,
            session,
            language="en-IN",
            readings=[HINDI_READING, ENGLISH_READING],
        )

        assert recording.spoken_language is None

    async def test_a_claim_the_characters_support_is_kept(self, client: AsyncClient) -> None:
        session = await register(client, email="dl7@example.com")

        recording = await read_with(
            client,
            session,
            language="en-IN",
            readings=[ENGLISH_READING],
        )

        assert recording.spoken_language == "te-IN"

    async def test_romanised_speech_is_believed(self, client: AsyncClient) -> None:
        """The asymmetry that keeps this check from doing harm.

        Most Telugu transcripts come back romanised, and Latin letters prove
        nothing about which language was spoken. A check that treated them as
        evidence would throw away the correct answer for the recordings this
        product is used for most.
        """
        session = await register(client, email="dl8@example.com")

        recording = await read_with(
            client,
            session,
            language="en-IN",
            readings=[ENGLISH_READING],
            transcript="00:00 Speaker 1: Rahul, Friday nati ki deck pamputara?",
        )

        assert recording.spoken_language == "te-IN"


class TestSwitchingTheChip:
    async def test_a_chip_matching_the_stored_language_still_gets_a_reading(
        self, client: AsyncClient
    ) -> None:
        """What the client used to skip, and the server used to copy.

        `translate` short-circuited on `language == recording.language` — a
        comparison between two requests, proving nothing about the text. With
        a Hindi summary stored under an English chip it stored the Hindi *as*
        the English translation, so every chip showed Hindi.

        Written against a row in the broken state on purpose: extraction now
        repairs these at the source, and this is the path that still has to
        rescue the rows written before it did.
        """
        session = await register(client, email="dl9@example.com")
        recording = await read_with(client, session, language="en-IN", readings=[ENGLISH_READING])

        # Put it back into the state the bug produced: English chip, Hindi
        # prose, and nothing anywhere saying so.
        async with session_scope() as db:
            row = await db.get(Recording, recording.id)
            assert row is not None
            row.summary = HINDI_READING["summary"]
            row.key_points = list(HINDI_READING["key_points"])
            row.spoken_language = None

        async with session_scope() as db:
            service = RecordingService(
                db,
                get_storage_provider(),
                ScriptedLlm(TELUGU_TRANSCRIPT, [ENGLISH_READING, ENGLISH_READING]),
            )
            fixed = await service.translate(
                owner_id=session["user"]["id"], recording_id=recording.id, language="en-IN"
            )

        shown = fixed.translations.get("en-IN", {})
        assert shown, "the chip's own language got no bundle at all"
        assert not scripts.is_mixed(shown.get("summary"), expected=scripts.LATIN)

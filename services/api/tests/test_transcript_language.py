"""The transcript, in the language the reader chose.

This reverses an argument the code itself used to make. The transcript was
excluded from translation on the grounds that it is the record of what was
said, and that a translated one is a different document — "how a quote gets
attributed to somebody who never said it".

That is true, and it was the wrong trade. Somebody who does not read Telugu
gets nothing at all from a Telugu transcript, so the choice was never
between the real words and a translation of them; it was between a
translation and an unreadable page. The spoken words stay on the recording
and both clients keep them one tap away, which is what actually answers the
original objection.

What these pin is mostly the ways the new behaviour can go wrong quietly.
A translation that comes back the wrong length does not mangle a sentence —
it reattributes every turn after the gap to the wrong speaker, which is a
meeting where the wrong person appears to have agreed to something. And a
transcript too long to translate must cost the transcript, never the
summary.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from toktok.modules.recordings.service import TRANSCRIPT_SCHEMA

SERVICE = (
    Path(__file__).resolve().parents[1] / "toktok" / "modules" / "recordings" / "service.py"
).read_text(encoding="utf-8")

#: The helper, from its def to the start of the next one. Sliced by the
#: following definition rather than by a character count, which silently
#: truncated this and made a test pass against the half it could see.
SEGMENTS_HELPER = SERVICE.split("async def _translate_segments")[1].split(
    chr(10) + "    async def "
)[0]


def _segments() -> dict[str, Any]:
    """The `segments` property of the schema, narrowed on the way out.

    `TRANSCRIPT_SCHEMA` is a dict literal, so mypy gives its values the
    widest type that fits and indexing twice into it is an error rather than
    `Any`. Two `# type: ignore[index]` comments used to stand here, which
    silenced the complaint and told the next reader that indexing a schema is
    unsound — it is not; the schema simply has no declared shape. Asserting
    the shape is both honest and a better failure: a schema reorganised out
    from under these tests says so here rather than at the comparison.
    """
    properties = TRANSCRIPT_SCHEMA["properties"]
    assert isinstance(properties, dict)
    segments = properties["segments"]
    assert isinstance(segments, dict)
    return segments


class TestTheTranscriptIsTranslated:
    def test_there_is_a_schema_for_it(self) -> None:
        assert TRANSCRIPT_SCHEMA["required"] == ["segments"]

    def test_it_asks_turn_by_turn_rather_than_as_one_block(self) -> None:
        # Translating the flattened text would give a wall of prose with the
        # turns dissolved into it — unreadable beside an audio player, where
        # the whole point is following along.
        assert _segments()["type"] == "array"

    def test_the_schema_warns_about_the_count(self) -> None:
        description = _segments()["description"]
        assert "same number" in description
        assert "wrong person" in description

    def test_it_is_a_separate_call_from_the_summary(self) -> None:
        # A summary is four sentences and a transcript is an hour of talking.
        # Sharing a request lets the long one decide the token budget for the
        # short one, and a truncated summary is worse than a slow one.
        assert "_translate_segments" in SERVICE
        assert "max_tokens=16384" in SERVICE


class TestWhenItCannotBeDone:
    def test_a_failed_transcript_does_not_lose_the_summary(self) -> None:
        # The summary has already been translated by the time the transcript
        # is attempted. Raising here would throw it away to report a failure
        # in the part most people do not read.
        assert "return None" in SEGMENTS_HELPER
        assert "recordings.transcript_not_translated" in SEGMENTS_HELPER

    def test_a_misaligned_translation_is_refused_whole(self) -> None:
        # Not "use what lines up". The entries are positional against speaker
        # labels the model never saw, so a short list silently reattributes
        # every later turn rather than dropping one.
        assert "len(translated) != len(turns)" in SEGMENTS_HELPER
        assert "recordings.transcript_misaligned" in SEGMENTS_HELPER

    def test_the_labels_come_from_the_original(self) -> None:
        # Speaker and timestamp are taken from the recording, never from the
        # model's answer — it was not sent them and cannot have changed them.
        assert 'turn.get("speaker")' in SEGMENTS_HELPER
        assert 'turn.get("start")' in SEGMENTS_HELPER
        assert "strict=True" in SEGMENTS_HELPER, (
            "a length mismatch would be silently truncated by zip"
        )


class TestTheCostIsBounded:
    def test_a_language_already_translated_is_never_translated_twice(self) -> None:
        assert "if language in recording.translations:" in SERVICE

    def test_nothing_is_translated_into_the_language_it_was_spoken_in(self) -> None:
        """The cost bound, and it had to be narrowed to be correct.

        It used to read `if language == recording.language`, which skipped
        the work whenever the *summary* was already in the asked-for
        language. That is not the same question: `recording.language` is the
        chip somebody picked before they started talking, and a Telugu
        conversation recorded with the English chip has an English summary
        over a Telugu transcript. Asking for English did nothing, so the one
        unreadable thing on the screen was the one thing nothing would
        translate.

        The bound now comes off `spoken_language`, which is the field that
        actually answers "is this already in that language".
        """
        translate = SERVICE.split("async def translate")[1]
        assert "_same_language(recording.spoken_language, language)" in translate

    def test_the_result_is_cached_on_the_row(self) -> None:
        # Per language, not per viewer: nine people reading one meeting in
        # two languages cost two translations, and flipping between them
        # after that costs nothing.
        assert "recording.translations = {" in SERVICE
        assert '**({"segments": segments} if segments is not None else {})' in SERVICE


class TestTheOldArgumentIsAnswered:
    def test_the_spoken_words_are_still_stored(self) -> None:
        # The objection was that a translated transcript misattributes
        # quotes. It is answered by keeping the original rather than by
        # refusing to translate — nothing here overwrites `segments`.
        assert "recording.segments = " not in SERVICE.split("async def translate")[1]

    def test_both_clients_offer_the_original(self) -> None:
        root = Path(__file__).resolve().parents[3] / "apps"
        for path in [
            root / "mobile" / "app" / "(app)" / "recordings.tsx",
            root / "web" / "app" / "(app)" / "recordings" / "page.tsx",
        ]:
            source = path.read_text(encoding="utf-8")
            assert "transcriptIsTranslated" in source, f"{path.name} shows no way back"
            # The control, by what it does rather than by its exact words:
            # the toggle flips `spokenTranscript`, and that is what puts the
            # spoken turns back on screen. Pinning the label meant this test
            # failed when the label was improved to name the language — which
            # is a test complaining about the wrong thing.
            assert "setSpokenTranscript" in source, f"{path.name} has no control for it"

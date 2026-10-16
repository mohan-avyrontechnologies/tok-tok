"""The chip decides every word on the screen, including the transcript.

The rule, in one line: transcript, summary, key points and read-aloud all
follow the language the reader picked, with what was actually said one tap
away.

## What was wrong

One column was answering two questions. `recordings.language` is the chip
somebody taps before they start talking, and it decides which language the
summary is *written* in. It is not a claim about the audio — but `translate`
read it as one:

    if language == recording.language or language in translations:
        return recording

So a Telugu conversation recorded with the English chip selected produced an
English summary above a transcript of romanised Telugu, and asking for
English did nothing at all, because the row already said English. The one
thing on the screen the reader could not read was the one thing nothing would
translate.

`spoken_language` is the second answer, judged from the transcript rather
than taken from the chip. Null means *unknown* — every recording read before
the question existed — and unknown is deliberately not treated as agreement.
"""

from __future__ import annotations

from typing import Any

import pytest

from toktok.modules.recordings.service import (
    SUMMARY_SCHEMA,
    _language_tag,
    _same_language,
)


class TestWhichTagsNameTheSameLanguage:
    """`te` and `te-IN` are one language. Null is not a language at all."""

    @pytest.mark.parametrize(
        ("left", "right"),
        [
            ("te-IN", "te-IN"),
            ("te", "te-IN"),
            ("te-IN", "te"),
            ("TE-in", "te-IN"),
            ("en-IN", "en-US"),
        ],
    )
    def test_the_same(self, left: str, right: str) -> None:
        assert _same_language(left, right) is True

    @pytest.mark.parametrize(
        ("left", "right"),
        [
            ("te-IN", "en-IN"),
            ("hi-IN", "te-IN"),
        ],
    )
    def test_different(self, left: str, right: str) -> None:
        assert _same_language(left, right) is False

    def test_unknown_is_never_a_match(self) -> None:
        """The decision that makes old recordings behave sanely.

        A recording read before `spoken_language` existed has null, and the
        honest reading of null is "nobody asked". Treating it as "the same as
        the chip" would assert that every English-chip recording was an
        English conversation — which is the exact claim that was wrong.

        It cuts the other way too: `translate` must not skip the transcript
        because of a null, and the client must not spend a model call on one.
        Unknown leaves the door open and costs nothing until somebody re-reads
        the recording.
        """
        assert _same_language(None, "en-IN") is False
        assert _same_language("en-IN", None) is False
        assert _same_language(None, None) is False
        assert _same_language("", "en-IN") is False


class TestWhatCountsAsALanguageTag:
    """Narrow, because this value decides whether a model gets called."""

    @pytest.mark.parametrize("tag", ["te", "te-IN", "en-US", "hi-IN", "kn"])
    def test_accepted(self, tag: str) -> None:
        assert _language_tag(tag) == tag

    @pytest.mark.parametrize(
        "raw",
        [
            # What a model says when it answers the question in prose. Stored
            # as-is, this would match no chip ever offered, so every open of
            # the recording would translate the transcript again — one model
            # call per glance, for ever.
            "Telugu",
            "mostly Telugu with some English",
            "the speakers used Telugu",
            "",
            "   ",
            "t",
            None,
            42,
            ["te-IN"],
        ],
    )
    def test_refused(self, raw: object) -> None:
        assert _language_tag(raw) is None

    def test_it_is_trimmed(self) -> None:
        assert _language_tag("  te-IN  ") == "te-IN"


class TestTheModelIsAskedWhatItHeard:
    def test_the_schema_asks_for_the_spoken_language(self) -> None:
        """And asks for a tag, with the distinction spelled out.

        Checked because the prompt is the whole mechanism here: there is no
        audio-language detection in this pipeline, only a model reading a
        transcript and being asked a clear question.
        """
        field: dict[str, Any] = SUMMARY_SCHEMA["properties"]["spoken_language"]
        assert field["type"] == "string"
        described = field["description"].lower()
        assert "actually spoken" in described
        # The two traps, both of which produced the bug.
        assert "not what the summary" in described
        assert "latin letters is still telugu" in described

    def test_it_is_not_required(self) -> None:
        """A model that cannot tell must be allowed to say nothing.

        Requiring it would push a guess into the field, and a wrong tag here
        translates a transcript that was already right — turning a readable
        page into a round trip through another language.
        """
        assert "spoken_language" not in SUMMARY_SCHEMA["required"]

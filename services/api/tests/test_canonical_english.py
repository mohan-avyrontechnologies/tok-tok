"""A spoken message, stored in English with the real words beside it.

This reverses an earlier decision, and the reversal is the interesting part.

The product used to store a voice message in the language it was spoken in
and translate it for everybody else. That gives a Telugu sentence rendered
into Hindi for one reader, English for another and left alone for a third —
three documents with no agreed original, each translation made from a
different source, and "what did they actually say?" answered differently
depending on who is asking.

So the stored body of a spoken message is now English, canonically, and
``original_body`` holds the sentence that was really spoken. Every other
language is produced from the one English text; "Show original" reveals the
one real one.

Two consequences are easy to get wrong and are what these mostly pin.

A reader whose language *is* the spoken language must be served the real
words, not a translation of the English rendering of them — a round trip
that reconstructs a sentence the database is still holding, costing a model
call to produce a worse answer.

And a typed message must be untouched by all of this. Somebody who types in
Telugu already has their own words in ``body``; giving them an "original"
that is a copy of it would make the column mean two different things and put
a "Show original" control on a message that has nothing else to show.
"""

from __future__ import annotations

import re
from pathlib import Path

from toktok.core.intent import INTENT_SCHEMA, VoiceIntent

API = Path(__file__).resolve().parents[1] / "toktok"


class TestTheExtractionAsksForBoth:
    def test_english_is_required_not_optional(self) -> None:
        # Optional would mean the model may decline, and the fallback for a
        # missing English rendering is to store the spoken words as the
        # canonical body — silently reintroducing exactly what this replaced.
        assert "message_body_english" in INTENT_SCHEMA["required"]  # type: ignore[operator]

    def test_it_asks_for_a_message_rather_than_a_translation(self) -> None:
        # The wording matters. "Translate this" produces translationese that
        # reads as a machine artefact; this is the version most recipients
        # will see, and it has to read like something a person wrote.
        description = INTENT_SCHEMA["properties"]["message_body_english"]["description"]  # type: ignore[index]
        assert "natural English" in description
        assert "not as a translation" in description

    def test_the_spoken_words_are_still_asked_for(self) -> None:
        # Both, in one call. Asking separately would double the cost of every
        # voice message to produce two halves of one answer.
        description = INTENT_SCHEMA["properties"]["message_body"]["description"]  # type: ignore[index]
        assert "own words and language" in description


class TestWhatGetsStored:
    def test_the_canonical_body_is_the_english_one(self) -> None:
        source = (API / "modules" / "ai_router" / "service.py").read_text(encoding="utf-8")
        assert "message_body=extracted.message_body_english or extracted.message_body" in source, (
            "the routing row no longer stores English as the canonical body"
        )

    def test_the_rule_based_path_still_works(self) -> None:
        # `intent_rules.extract` supplies no English rendering — its input is
        # already Latin and there is nothing to convert. The `or` fallback is
        # what keeps that path storing the only body it has rather than an
        # empty string.
        assert VoiceIntent(intent="send_message").message_body_english == ""

    def test_an_original_is_only_kept_when_it_differs(self) -> None:
        # A speaker who spoke English has no second version, and storing a
        # copy would put a "Show original" control on a message whose
        # original is already on screen.
        source = (API / "modules" / "ai_router" / "service.py").read_text(encoding="utf-8")
        block = source.split("message_body_original=")[1][:400]
        assert "!=" in block, "the original is stored even when it is identical to the body"

    def test_editing_before_sending_clears_the_original(self) -> None:
        # They rewrote it, so it is theirs and not a rendering of anything.
        # Offering "Show original" after an edit would reveal a sentence that
        # no longer corresponds to what is on screen.
        source = (API / "modules" / "ai_router" / "router.py").read_text(encoding="utf-8")
        assert "routing.message_body_original = None" in source


class TestWhoSeesWhat:
    def test_a_reader_of_the_spoken_language_gets_the_real_words(self) -> None:
        source = (API / "modules" / "messages" / "service.py").read_text(encoding="utf-8")
        assert "message.translated_body = message.original_body" in source, (
            "a Telugu reader of a Telugu-spoken message is being served a "
            "translation of the English instead of what was said"
        )

    def test_a_cached_translation_does_not_overwrite_the_real_words(self) -> None:
        # Order matters here and the bug would be invisible: both values are
        # plausible Telugu, and only one of them is what the person said.
        source = (API / "modules" / "messages" / "service.py").read_text(encoding="utf-8")
        assert "message.translated_body or rendered.get(message.id)" in source

    def test_the_worker_does_not_translate_into_the_spoken_language(self) -> None:
        worker = (
            Path(__file__).resolve().parents[3]
            / "services"
            / "worker"
            / "toktok_worker"
            / "tasks"
            / "translate.py"
        ).read_text(encoding="utf-8")
        assert "message.original_language" in worker, (
            "English is being translated back into the language it was spoken "
            "in, to reconstruct a sentence already on the row"
        )


class TestATypedMessageIsUntouched:
    def test_the_original_columns_are_nullable(self) -> None:
        source = (API / "db" / "models.py").read_text(encoding="utf-8")
        block = re.search(r"original_body: Mapped\[(.*?)\]", source)
        assert block is not None
        assert "None" in block.group(1), "a typed message would be forced to carry an original"

    def test_send_only_stores_an_original_when_given_one(self) -> None:
        source = (API / "modules" / "messages" / "service.py").read_text(encoding="utf-8")
        assert 'original_body=(original_body or "").strip() or None' in source, (
            "an empty original would be stored as an empty string rather than "
            "null, and every typed message would claim to have one"
        )

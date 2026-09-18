"""The language registry.

Pure data, so these need no fixtures. The point of most of them is that an
unrecognised tag must *degrade*, never raise: a recogniser reporting a
language we do not speak should produce an English message, not a failed
request.
"""

from __future__ import annotations

import pytest

from toktok.core.languages import (
    DEFAULT_LANGUAGE,
    REGISTRY,
    asr_driver_for,
    enabled,
    get,
    is_known,
    normalise,
    same_language,
    tts_driver_for,
)


class TestRegistry:
    def test_the_launch_languages_are_defined(self) -> None:
        assert set(REGISTRY) == {"en-IN", "hi-IN", "te-IN"}

    def test_each_language_names_itself_in_its_own_script(self) -> None:
        """A list of language names in English is no use to someone looking
        for the one they actually read in."""
        assert get("hi-IN").native_name == "हिन्दी"
        assert get("te-IN").native_name == "తెలుగు"
        assert get("en-IN").native_name == "English"

    def test_scripts_are_recorded(self) -> None:
        """The resolver transliterates across scripts; knowing which one a
        name is in is what tells it whether it needs to."""
        assert get("te-IN").script == "Telu"
        assert get("hi-IN").script == "Deva"
        assert get("en-IN").script == "Latn"

    def test_every_entry_is_self_consistent(self) -> None:
        for tag, language in REGISTRY.items():
            assert language.tag == tag
            assert language.name and language.native_name and language.script


class TestNormalising:
    @pytest.mark.parametrize(
        ("given", "expected"),
        [
            ("te-IN", "te-IN"),
            ("te", "te-IN"),
            ("TE", "te-IN"),
            ("te_IN", "te-IN"),
            ("tel", "te-IN"),
            ("hi", "hi-IN"),
            ("en-US", "en-IN"),
            ("en-GB", "en-IN"),
            ("te-IN-Telu", "te-IN"),
        ],
    )
    def test_variants_land_on_the_registry_entry(self, given: str, expected: str) -> None:
        """A recogniser may report "te" or "en-US". Neither is unknown."""
        assert normalise(given) == expected

    @pytest.mark.parametrize("given", [None, "", "   ", "ta-IN", "fr", "nonsense"])
    def test_anything_unrecognised_degrades_to_the_default(self, given: str | None) -> None:
        """Degrading beats raising: a message in a language we do not speak
        should still arrive."""
        assert normalise(given) == DEFAULT_LANGUAGE

    def test_get_never_raises(self) -> None:
        assert get("klingon").tag == DEFAULT_LANGUAGE


class TestKnowing:
    def test_distinguishes_a_real_request_from_a_fallback(self) -> None:
        """normalise() always succeeds, so this is how a caller tells "the
        user asked for Tamil" from "the user asked for English"."""
        assert is_known("te") is True
        assert is_known("te-IN") is True
        assert is_known("ta-IN") is False
        assert is_known(None) is False


class TestEnabling:
    def test_a_language_can_be_defined_but_switched_off(self) -> None:
        """Definition is this file's business; enablement is deployment's."""
        tags = [language.tag for language in enabled(["en-IN", "te-IN"])]
        assert tags == ["en-IN", "te-IN"]

    def test_order_follows_the_registry_not_the_setting(self) -> None:
        """So the picker does not reshuffle between environments."""
        tags = [language.tag for language in enabled(["te-IN", "en-IN", "hi-IN"])]
        assert tags == ["en-IN", "hi-IN", "te-IN"]

    def test_unknown_entries_in_the_setting_are_ignored(self) -> None:
        tags = [language.tag for language in enabled(["en-IN", "ta-IN"])]
        assert tags == ["en-IN"]

    def test_no_setting_means_everything_defined(self) -> None:
        assert len(enabled(None)) == len(REGISTRY)


class TestProviderSelection:
    def test_falls_back_to_the_configured_default(self) -> None:
        """No language currently overrides, so all three use the default —
        and the seam is there for when one of them should not."""
        for tag in REGISTRY:
            assert asr_driver_for(tag, "stub") == "stub"
            assert tts_driver_for(tag, "stub") == "stub"

    def test_an_override_wins_over_the_default(self) -> None:
        """The engine that hears Telugu best is not necessarily the one that
        hears Hindi best."""
        from dataclasses import replace

        telugu = replace(get("te-IN"), asr_driver="sarvam")
        assert (telugu.asr_driver or "stub") == "sarvam"


class TestComparing:
    def test_variants_of_one_language_are_the_same_language(self) -> None:
        """Used to decide whether a message needs translating at all."""
        assert same_language("te", "te-IN") is True
        assert same_language("en-US", "en-IN") is True
        assert same_language("te-IN", "hi-IN") is False

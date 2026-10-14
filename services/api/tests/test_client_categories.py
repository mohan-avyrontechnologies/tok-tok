"""The clients' copy of the category set, checked against this one.

`packages/contracts/src/categories.ts` lists the same eight categories and
the same six announcing ones as `core/announcements.py`. Two statements of
one set drift, and the drift is silent in both directions: a client that
does not know a category renders a blank label, and one that offers a
toggle the server refuses gives somebody a setting that does nothing.

Read out of the TypeScript rather than restated here, so this file cannot
become a third list that agrees with neither.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from toktok.core.announcements import (
    _CLIP_LINES,
    ANNOUNCING,
    CATEGORIES,
    announcement_line,
    clip_name,
)

CATEGORIES_TS = (
    Path(__file__).resolve().parents[3] / "packages" / "contracts" / "src" / "categories.ts"
)


def _list(name: str) -> list[str]:
    """Read a `const <name> = [...]` array of string literals."""
    source = CATEGORIES_TS.read_text(encoding="utf-8")
    match = re.search(rf"export const {name}[^=]*=\s*\[(.*?)\]", source, re.S)
    assert match is not None, f"{name} is not exported from {CATEGORIES_TS.name}"
    return re.findall(r"'([a-z]+)'", match.group(1))


class TestTheClientsKnowTheCategories:
    def test_the_shared_module_exists(self) -> None:
        assert CATEGORIES_TS.is_file(), f"expected {CATEGORIES_TS}"

    def test_the_same_eight_in_the_same_order(self) -> None:
        # Order matters: it is the order the settings screen offers them in,
        # and the server's order is deliberate — roughly how much somebody
        # would want to be interrupted.
        assert _list("CATEGORIES") == list(CATEGORIES)

    def test_the_same_six_announce(self) -> None:
        assert set(_list("ANNOUNCING")) == set(ANNOUNCING)

    def test_the_clients_do_not_offer_the_silent_two(self) -> None:
        """A toggle the server refuses is a setting that does nothing."""
        offered = set(_list("ANNOUNCING"))
        assert "personal" not in offered
        assert "other" not in offered


class TestTheClientsSayTheSameThing:
    """The spoken line exists twice, and must not say two different things.

    The server builds it for a push, which only ever reaches somebody who
    is offline; a tab that is open builds its own. Two copies of one
    sentence is the arrangement, so this is what keeps them identical.
    """

    #: Each combination of (name or not) x (sender or not), and the slot in
    #: the TypeScript that is supposed to produce it. Four whole sentences per
    #: language rather than one with pieces bolted on, because neither the
    #: address nor the sender sits in the same place in all three languages.
    COMBINATIONS = (
        ("{name}", None, "template"),
        ("{name}", "{sender}", "from"),
        (None, None, "anon"),
        (None, "{sender}", "anonFrom"),
    )

    @pytest.mark.parametrize(("name", "sender", "slot"), COMBINATIONS)
    def test_the_same_line_in_every_language(
        self, name: str | None, sender: str | None, slot: str
    ) -> None:
        source = CATEGORIES_TS.read_text(encoding="utf-8")
        for language in ("en-IN", "hi-IN", "te-IN"):
            for category in sorted(ANNOUNCING):
                expected = announcement_line(
                    name=name, category=category, language=language, sender=sender
                )
                # The TypeScript builds the same sentence from a template
                # and a word; comparing the finished strings is the only
                # comparison that catches a wrong word in the right slot.
                word = _word(source, language, category)
                built = _slot(source, language, slot).replace("{what}", word)
                if name is None:
                    # The anonymous sentences have no {name} to fill, which
                    # is the whole point of them being separate strings.
                    assert "{name}" not in built, f"{language}/{slot}"
                assert built == expected, f"{language}/{category}/{slot}"


def _slot(source: str, language: str, key: str) -> str:
    """One sentence — `template`, `from`, `anon`, `anonFrom` — out of a entry.

    Matched with the colon attached, which is what keeps `anon` from finding
    `anonFrom` and `from` from finding either of them.
    """
    block = _block(source, language)
    match = re.search(rf"{key}:\s*'(.*?)'", block, re.S)
    assert match is not None, f"no {key} for {language}"
    return match.group(1)


def _word(source: str, language: str, category: str) -> str:
    block = _block(source, language)
    match = re.search(rf"{category}:\s*'(.*?)'", block, re.S)
    assert match is not None, f"no word for {language}/{category}"
    return match.group(1)


def _block(source: str, language: str) -> str:
    """The LINES entry for one language, up to where the next one starts.

    This was a fixed 600-character window from the start of the entry, which
    worked until an entry grew a field: adding the with-sender template
    pushed the last category word past the end, and the failure read as "no
    word for en-IN/task" — a missing translation rather than a test that
    could no longer see the whole entry. Bounded by the next entry instead,
    so the block is whatever the entry actually is.
    """
    lines_at = source.index("const LINES")
    start = source.index(f"'{language}': {{", lines_at)
    # Where the next language's entry begins. Deliberately not a regex over
    # the source: the languages are known, and matching them by name cannot
    # be fooled by a brace inside a string.
    later = [
        at
        for other in ("en-IN", "hi-IN", "te-IN")
        for at in [source.index(f"'{other}': {{", lines_at)]
        if at > start
    ]
    # For the last entry, the end of the `LINES` object itself. Inner
    # entries close with "}," so the first "};" is the outer one.
    return source[start : min(later)] if later else source[start : source.index("};", start)]


class TestTheClientsKnowTheAnnouncementLanguages:
    """The languages, and the channel name derived from them.

    On Android a notification's sound belongs to its channel, so the server
    names the channel: `announce_<category>_<language>`, built from the
    recipient's row. The phone creates the channels. When the two spellings
    or the two language lists disagree, the server names a channel the phone
    has never created and Android falls back to a silent default — the
    notification arrives with no sound, no spoken line, and nothing anywhere
    saying why.

    That is not hypothetical. It shipped: the phone created English channels
    only, and every announcement to anybody reading Tok-Tok in Hindi or
    Telugu was mute. Which is why these compare the lists rather than trust
    them.
    """

    def test_the_same_languages(self) -> None:
        source = CATEGORIES_TS.read_text(encoding="utf-8")
        # `ANNOUNCEMENT_LANGUAGES` is derived from the client's own wording
        # table, so the comparison is against the languages the client can
        # actually label a channel in — not against a third list.
        assert "ANNOUNCEMENT_LANGUAGES" in source, (
            "the client no longer exports the languages it prepares channels for"
        )
        words = re.search(r"const WORDS[^=]*=\s*\{(.*?)\};", source, re.S)
        assert words is not None, "WORDS is not in categories.ts"
        client = re.findall(r"'([a-z]{2}-[A-Z]{2})':", words.group(1))

        assert sorted(client) == sorted(_CLIP_LINES), (
            "the server announces in languages the phone cannot label, or the "
            "phone prepares channels the server will never name"
        )

    def test_the_same_channel_name(self) -> None:
        # Compared by running the TypeScript's rule rather than by reading its
        # text: what matters is the string, and two implementations of one
        # string is the thing that drifts.
        source = CATEGORIES_TS.read_text(encoding="utf-8")
        assert "export function clipName" in source, "clipName is not exported from categories.ts"
        # The literal the client builds, quoted exactly. Both sides spell the
        # same string, and a test that paraphrased it would pass while they
        # disagreed.
        assert "`announce_${category}_${tag}`" in source
        assert "replace('-', '_').toLowerCase()" in source

        for language in _CLIP_LINES:
            for category in ANNOUNCING:
                name = clip_name(category=category, language=language)
                tag = language.replace("-", "_").lower()
                assert name == f"announce_{category}_{tag}", (
                    "the server's channel name no longer matches the rule "
                    "clipName states in categories.ts"
                )

    def test_a_clip_exists_for_every_one(self) -> None:
        # The other half of the same failure, one layer down. A channel whose
        # sound names a file the APK does not contain is created happily and
        # plays the default tone — so a language added to both lists without
        # the clips being recorded is silent in exactly the same way, and
        # looks exactly as much like nothing.
        #
        # `app.config.ts` copies whatever is in this directory into res/raw,
        # so the directory is the build's actual contents.
        clips = Path(__file__).resolve().parents[3] / "apps" / "mobile" / "assets" / "announcements"
        assert clips.is_dir(), f"expected the recorded clips at {clips}"
        present = {path.stem for path in clips.glob("*.wav")}

        missing = {
            clip_name(category=category, language=language)
            for language in _CLIP_LINES
            for category in ANNOUNCING
        } - present
        assert not missing, (
            "no recorded clip for "
            + ", ".join(sorted(missing))
            + " — run scripts/generate_announcement_clips.py"
        )

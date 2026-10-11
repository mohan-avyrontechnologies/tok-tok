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

from toktok.core.announcements import ANNOUNCING, CATEGORIES, announcement_line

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

    def test_the_same_line_in_every_language(self) -> None:
        source = CATEGORIES_TS.read_text(encoding="utf-8")
        for language in ("en-IN", "hi-IN", "te-IN"):
            for category in sorted(ANNOUNCING):
                expected = announcement_line(name="{name}", category=category, language=language)
                # The TypeScript builds the same sentence from a template
                # and a word; comparing the finished strings is the only
                # comparison that catches a wrong word in the right slot.
                word = _word(source, language, category)
                template = _template(source, language)
                built = template.replace("{name}", "{name}").replace("{what}", word)
                assert built == expected, f"{language}/{category}"


def _template(source: str, language: str) -> str:
    block = _block(source, language)
    match = re.search(r"template:\s*'(.*?)'", block, re.S)
    assert match is not None, f"no template for {language}"
    return match.group(1)


def _word(source: str, language: str, category: str) -> str:
    block = _block(source, language)
    match = re.search(rf"{category}:\s*'(.*?)'", block, re.S)
    assert match is not None, f"no word for {language}/{category}"
    return match.group(1)


def _block(source: str, language: str) -> str:
    """The LINES entry for one language."""
    start = source.index(f"'{language}': {{", source.index("const LINES"))
    return source[start : start + 600]

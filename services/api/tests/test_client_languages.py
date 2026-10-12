"""The clients' copy of the language set, checked against this one.

`packages/contracts/src/languages.ts` lists the same languages and the same
aliases as `core/languages.py`. Two statements of one set drift, and every
way they can drift is silent:

- A client offering a language the server does not know gives somebody a
  setting that cannot work. They pick it, nothing fails, and every message
  they receive stays in a language they did not choose.
- A client that cannot fold "te" onto "te-IN" the way the server does
  decides a message needs translating when it is already in the reader's
  language — so a reader is handed their own words back through a model, and
  pays for it.
- A language in the server's registry and missing from the client's never
  appears in the picker, so nobody can ever select it and the feature looks
  like it was never built.

Read out of the TypeScript rather than restated here, so this file cannot
become a third list that agrees with neither.
"""

from __future__ import annotations

import re
from pathlib import Path

from toktok.core.languages import _ALIASES, DEFAULT_LANGUAGE, REGISTRY, normalise

LANGUAGES_TS = (
    Path(__file__).resolve().parents[3] / "packages" / "contracts" / "src" / "languages.ts"
)


def _source() -> str:
    return LANGUAGES_TS.read_text(encoding="utf-8")


def _tags() -> list[str]:
    """The tags the client offers, in the order it offers them."""
    block = re.search(r"export const LANGUAGES[^=]*=\s*\[(.*?)\];", _source(), re.S)
    assert block is not None, "LANGUAGES is not exported from languages.ts"
    return re.findall(r"tag:\s*'([a-zA-Z-]+)'", block.group(1))


def _aliases() -> dict[str, str]:
    block = re.search(r"const ALIASES[^=]*=\s*\{(.*?)\};", _source(), re.S)
    assert block is not None, "ALIASES is not in languages.ts"
    return dict(re.findall(r"'?([a-z-]+)'?:\s*'([a-zA-Z-]+)'", block.group(1)))


class TestTheClientsKnowTheLanguages:
    def test_the_shared_module_exists(self) -> None:
        assert LANGUAGES_TS.is_file(), f"expected {LANGUAGES_TS}"

    def test_the_same_languages_in_the_same_order(self) -> None:
        # Order matters: it is the order the picker offers them in, and
        # English is deliberately first because it is the fallback when a tag
        # resolves to nothing.
        assert _tags() == list(REGISTRY)

    def test_the_same_default(self) -> None:
        match = re.search(r"export const DEFAULT_LANGUAGE = '([a-zA-Z-]+)'", _source())
        assert match is not None
        assert match.group(1) == DEFAULT_LANGUAGE

    def test_the_native_names_are_what_a_person_reads(self) -> None:
        # The labels on the buttons. A list of language names in English is no
        # use to somebody looking for the one they actually read in, which is
        # exactly the moment they open this control.
        source = _source()
        for language in REGISTRY.values():
            assert language.native_name in source, (
                f"the client cannot label {language.tag} in its own script"
            )


class TestTheSameTagMeansTheSameThing:
    def test_the_same_aliases(self) -> None:
        assert _aliases() == _ALIASES

    def test_every_alias_the_server_folds_is_folded_by_the_client_too(self) -> None:
        # Stated as the property rather than as a list comparison, because
        # this is the one that costs money when it breaks: a recogniser
        # reporting "te" against a reader set to "te-IN" must be the same
        # language on both sides, or every such message is translated into
        # the language it is already in.
        client = _aliases()
        for alias, tag in _ALIASES.items():
            assert client.get(alias) == tag
            assert normalise(alias) == tag

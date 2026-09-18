"""The languages Tok-Tok speaks.

One entry per language, holding everything that differs between them: what to
call it, which script it is written in, which speech engine hears it best, and
which voice reads it back. Adding a language is adding an entry here — not
editing a list in the settings, a switch in the router, and a dropdown in the
web app until they agree.

Pure data and pure functions, so the registry can be checked without a
database, a network or a configured vendor.

Two things deliberately do *not* live here:

- Whether a language is **enabled**. That is deployment's business, and lives
  in ``TOKTOK_SUPPORTED_LANGUAGES``. A language can be defined and switched
  off.
- Which vendor a driver name means. That is the provider registry's business.
  This file says "Telugu is best heard by the ``sarvam`` driver"; it does not
  know what Sarvam is.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Language:
    """A language Tok-Tok can work in."""

    # BCP-47. Regional on purpose: "hi-IN" and "hi" are the same language, but
    # a recogniser tuned for Indian Hindi is not the same as a generic one.
    tag: str
    # What English calls it, for logs and admin surfaces.
    name: str
    # What speakers call it. A list of language names in English is no use to
    # someone looking for the one they actually read in.
    native_name: str
    # ISO 15924. The resolver transliterates across scripts, and knowing which
    # one a name is written in is what tells it whether it needs to.
    script: str

    # Per-language provider overrides. None means "use the configured
    # default". The engine that hears Telugu best is not necessarily the one
    # that hears Hindi best, which is the whole reason these are per language
    # rather than one global setting.
    asr_driver: str | None = None
    tts_driver: str | None = None
    tts_voice: str | None = None

    # Right-to-left. None of the launch languages are, but the field exists so
    # adding Urdu later is an entry rather than a layout rewrite.
    rtl: bool = False


# The launch set. English first because it is the fallback when a tag cannot
# be resolved at all.
REGISTRY: dict[str, Language] = {
    "en-IN": Language(
        tag="en-IN",
        name="English",
        native_name="English",
        script="Latn",
    ),
    "hi-IN": Language(
        tag="hi-IN",
        name="Hindi",
        native_name="हिन्दी",
        script="Deva",
    ),
    "te-IN": Language(
        tag="te-IN",
        name="Telugu",
        native_name="తెలుగు",
        script="Telu",
    ),
}

DEFAULT_LANGUAGE = "en-IN"

# Bare codes and common variants map onto the registry entry. A recogniser may
# report "te" or "en-US"; neither should be treated as an unknown language.
_ALIASES: dict[str, str] = {
    "en": "en-IN",
    "en-us": "en-IN",
    "en-gb": "en-IN",
    "eng": "en-IN",
    "hi": "hi-IN",
    "hin": "hi-IN",
    "te": "te-IN",
    "tel": "te-IN",
}


def normalise(tag: str | None) -> str:
    """Turn whatever arrived into a tag the registry knows.

    Falls back to the default rather than raising: an unrecognised language on
    an incoming message should degrade to English, not fail the request.
    """
    if not tag:
        return DEFAULT_LANGUAGE

    cleaned = tag.strip().replace("_", "-")
    if cleaned in REGISTRY:
        return cleaned

    lowered = cleaned.casefold()
    for known in REGISTRY:
        if known.casefold() == lowered:
            return known
    if lowered in _ALIASES:
        return _ALIASES[lowered]

    # "te-IN-Telu" or similar: try the primary subtag on its own.
    primary = lowered.split("-")[0]
    if primary in _ALIASES:
        return _ALIASES[primary]

    return DEFAULT_LANGUAGE


def get(tag: str | None) -> Language:
    """The language definition, always. Never raises."""
    return REGISTRY[normalise(tag)]


def is_known(tag: str | None) -> bool:
    """Whether this tag names a language the registry defines.

    Distinct from ``normalise``, which always succeeds — this is how a caller
    tells "the user asked for Tamil" from "the user asked for English".
    """
    if not tag:
        return False
    cleaned = tag.strip().replace("_", "-")
    lowered = cleaned.casefold()
    return (
        cleaned in REGISTRY
        or any(known.casefold() == lowered for known in REGISTRY)
        or lowered in _ALIASES
        or lowered.split("-")[0] in _ALIASES
    )


def enabled(allowed: list[str] | None = None) -> list[Language]:
    """Languages that are both defined and switched on for this deployment.

    Order follows the registry so the picker does not reshuffle between
    environments.
    """
    if allowed is None:
        return list(REGISTRY.values())

    permitted = {normalise(tag) for tag in allowed}
    return [language for tag, language in REGISTRY.items() if tag in permitted]


def asr_driver_for(tag: str | None, default: str) -> str:
    """Which speech engine should hear this language."""
    return get(tag).asr_driver or default


def tts_driver_for(tag: str | None, default: str) -> str:
    """Which engine should read this language aloud."""
    return get(tag).tts_driver or default


def same_language(left: str | None, right: str | None) -> bool:
    """Whether two tags mean the same language.

    Used to decide whether a message needs translating at all — "te" and
    "te-IN" do not.
    """
    return normalise(left) == normalise(right)

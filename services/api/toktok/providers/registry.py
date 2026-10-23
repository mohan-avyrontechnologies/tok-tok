"""Provider selection.

One place maps a driver name from configuration to a concrete adapter. Adding
a vendor means adding an adapter module and one entry here — no call site
changes, which is the whole point of the Protocol layer.

ASR resolution is per-language on purpose: the engine that handles Telugu
best is not necessarily the one that handles Hindi best, and P6 turns this
into a per-language table rather than a single default.
"""

from __future__ import annotations

from functools import lru_cache

from toktok.config import Settings, get_settings
from toktok.core import languages
from toktok.providers.anthropic import AnthropicLlmProvider
from toktok.providers.chain import ChainedLlmProvider
from toktok.providers.firebase import FirebasePushProvider
from toktok.providers.google import GoogleLlmProvider, GoogleTranslationProvider
from toktok.providers.groq import GroqLlmProvider
from toktok.providers.interfaces import (
    AsrProvider,
    GeocodingProvider,
    LlmProvider,
    MailProvider,
    PushProvider,
    StorageProvider,
    TranslationProvider,
    TtsProvider,
)
from toktok.providers.nominatim import NominatimGeocoder
from toktok.providers.resend import ResendMailProvider
from toktok.providers.s3 import S3StorageProvider
from toktok.providers.sarvam import SarvamAsrProvider, SarvamTtsProvider
from toktok.providers.smtp import SmtpMailProvider
from toktok.providers.stubs import (
    StubAsrProvider,
    StubGeocoder,
    StubLlmProvider,
    StubMailProvider,
    StubPushProvider,
    StubStorageProvider,
    StubTranslationProvider,
    StubTtsProvider,
)


class UnknownDriverError(RuntimeError):
    def __init__(self, kind: str, driver: str) -> None:
        super().__init__(
            f"No {kind} adapter is registered for driver {driver!r}. "
            f"Add one in toktok/providers/registry.py."
        )


# Cached per language, not globally: the engine that hears Telugu best is
# not necessarily the one that hears Hindi best, so each language resolves to
# its own adapter instance.
@lru_cache(maxsize=16)
def get_asr_provider(language: str | None = None) -> AsrProvider:
    settings = get_settings()
    driver = languages.asr_driver_for(language, settings.asr_driver)
    match driver:
        case "stub":
            return StubAsrProvider()
        case "sarvam":
            return SarvamAsrProvider(settings)
        case unknown:
            # Real engines plug in here. Nothing outside this module changes.
            raise UnknownDriverError("ASR", unknown)


@lru_cache(maxsize=1)
def get_llm_provider() -> LlmProvider:
    settings = get_settings()
    match settings.llm_driver:
        case "stub":
            return StubLlmProvider()
        case "anthropic":
            return AnthropicLlmProvider(settings)
        case "google":
            # Gemini first, Groq behind it when a key exists. The chain is
            # built here rather than inside the Gemini adapter because a
            # fallback across vendors is a composition decision, not
            # something one vendor's client should know about.
            #
            # No key means no chain: `ChainedLlmProvider` with one provider
            # would work, but a plain adapter is one fewer layer in every
            # stack trace for a deployment that has not opted in.
            gemini = GoogleLlmProvider(settings)
            if not settings.groq_api_key:
                return gemini
            return ChainedLlmProvider([gemini, GroqLlmProvider(settings)])
        case driver:
            raise UnknownDriverError("LLM", driver)


@lru_cache(maxsize=16)
def get_tts_provider(language: str | None = None) -> TtsProvider:
    settings = get_settings()
    driver = languages.tts_driver_for(language, settings.tts_driver)
    match driver:
        case "stub":
            return StubTtsProvider()
        case "sarvam":
            return SarvamTtsProvider(settings)
        case unknown:
            raise UnknownDriverError("TTS", unknown)


@lru_cache(maxsize=1)
def get_translation_provider() -> TranslationProvider:
    settings = get_settings()
    match settings.translation_driver:
        case "stub":
            return StubTranslationProvider()
        case "google":
            # Its own `GoogleLlmProvider` rather than `get_llm_provider()`, so
            # `translation_driver = google` means Gemini whatever the LLM driver
            # happens to be. Reading the other setting would make this one a
            # suggestion: with `llm_driver = stub` it would silently compose
            # over the stub, and with `anthropic` the provider recorded against
            # every cached translation would say "google" while Claude did the
            # work. The client is cheap; the ambiguity is not.
            return GoogleTranslationProvider(GoogleLlmProvider(settings))
        case unknown:
            raise UnknownDriverError("translation", unknown)


@lru_cache(maxsize=1)
def get_push_provider() -> PushProvider:
    settings = get_settings()
    match settings.push_driver:
        case "stub":
            return StubPushProvider()
        case "firebase":
            return FirebasePushProvider(settings)
        case driver:
            raise UnknownDriverError("push", driver)


@lru_cache(maxsize=1)
def get_mail_provider() -> MailProvider:
    settings = get_settings()
    match settings.mail_driver:
        case "stub":
            return StubMailProvider()
        case "smtp":
            return SmtpMailProvider(settings)
        case "resend":
            return ResendMailProvider(settings)
        case driver:
            raise UnknownDriverError("mail", driver)


@lru_cache(maxsize=1)
def get_geocoding_provider() -> GeocodingProvider:
    settings: Settings = get_settings()
    match settings.geocoding_driver:
        case "nominatim":
            return NominatimGeocoder(settings)
        case "stub":
            return StubGeocoder()
        case driver:
            raise UnknownDriverError("geocoding", driver)


@lru_cache(maxsize=1)
def get_storage_provider() -> StorageProvider:
    settings: Settings = get_settings()
    match settings.storage_driver:
        case "s3":
            return S3StorageProvider(settings)
        case "stub":
            return StubStorageProvider()
        case driver:
            raise UnknownDriverError("storage", driver)


def reset_provider_cache() -> None:
    """Clear memoised providers. Tests call this after overriding settings."""
    for fn in (
        get_asr_provider,
        get_llm_provider,
        get_tts_provider,
        get_translation_provider,
        get_push_provider,
        get_storage_provider,
        get_mail_provider,
        get_geocoding_provider,
    ):
        fn.cache_clear()

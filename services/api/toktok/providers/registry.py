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
from toktok.providers.interfaces import (
    AsrProvider,
    LlmProvider,
    PushProvider,
    StorageProvider,
    TtsProvider,
)
from toktok.providers.s3 import S3StorageProvider
from toktok.providers.stubs import (
    StubAsrProvider,
    StubLlmProvider,
    StubPushProvider,
    StubStorageProvider,
    StubTtsProvider,
)


class UnknownDriverError(RuntimeError):
    def __init__(self, kind: str, driver: str) -> None:
        super().__init__(
            f"No {kind} adapter is registered for driver {driver!r}. "
            f"Add one in toktok/providers/registry.py."
        )


@lru_cache(maxsize=1)
def get_asr_provider(language: str | None = None) -> AsrProvider:
    settings = get_settings()
    match settings.asr_driver:
        case "stub":
            return StubAsrProvider()
        case driver:
            # google / sarvam adapters land in P5 alongside the evaluation set.
            raise UnknownDriverError("ASR", driver)


@lru_cache(maxsize=1)
def get_llm_provider() -> LlmProvider:
    settings = get_settings()
    match settings.llm_driver:
        case "stub":
            return StubLlmProvider()
        case driver:
            # The anthropic adapter lands in P5.
            raise UnknownDriverError("LLM", driver)


@lru_cache(maxsize=1)
def get_tts_provider() -> TtsProvider:
    settings = get_settings()
    match settings.tts_driver:
        case "stub":
            return StubTtsProvider()
        case driver:
            raise UnknownDriverError("TTS", driver)


@lru_cache(maxsize=1)
def get_push_provider() -> PushProvider:
    settings = get_settings()
    match settings.push_driver:
        case "stub":
            return StubPushProvider()
        case driver:
            # The firebase adapter lands in P8.
            raise UnknownDriverError("push", driver)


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
        get_push_provider,
        get_storage_provider,
    ):
        fn.cache_clear()

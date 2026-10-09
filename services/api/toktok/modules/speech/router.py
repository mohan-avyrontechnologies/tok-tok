"""Speech module — languages, translation and read-back.

The language list is served rather than duplicated in each client, so
enabling a language is a server-side change and the clients cannot drift out
of step with what the backend actually supports.

Transcription lives here too once a real engine is configured; today it runs
through the stub adapter selected per language in the provider registry.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from toktok.api.deps import CurrentUserId, DbSession, SettingsDep
from toktok.api.rate_limit import speak_rate_limit, translate_rate_limit
from toktok.core import languages
from toktok.modules.speech.schemas import (
    LanguageListResponse,
    LanguageOut,
    SpeakRequest,
    SpokenMessage,
    TranslatedMessage,
    TranslateRequest,
)
from toktok.modules.speech.service import SpeechService
from toktok.providers.interfaces import StorageProvider, TranslationProvider
from toktok.providers.registry import (
    get_storage_provider,
    get_translation_provider,
    get_tts_provider,
)

router = APIRouter(tags=["speech"])

TranslatorDep = Annotated[TranslationProvider, Depends(get_translation_provider)]
StorageDep = Annotated[StorageProvider, Depends(get_storage_provider)]


def _service(
    db: DbSession,
    settings: SettingsDep,
    translator: TranslatorDep,
    storage: StorageDep,
) -> SpeechService:
    return SpeechService(db, settings, translator, storage)


ServiceDep = Annotated[SpeechService, Depends(_service)]


@router.get(
    "/languages",
    response_model=LanguageListResponse,
    summary="Languages this deployment supports",
)
async def list_languages(settings: SettingsDep) -> LanguageListResponse:
    """Defined in the registry, enabled by configuration.

    A language can be defined and switched off, so this returns the
    intersection rather than either one alone.

    Deliberately unauthenticated: the sign-up form offers a language picker,
    and someone choosing how to read the interface has not got an account
    yet. Nothing here is private — it is which languages this deployment
    speaks.
    """
    available = languages.enabled(settings.supported_languages)
    return LanguageListResponse(
        languages=[
            LanguageOut(
                tag=language.tag,
                name=language.name,
                native_name=language.native_name,
                script=language.script,
                rtl=language.rtl,
            )
            for language in available
        ],
        default=languages.normalise(settings.default_language),
    )


@router.post(
    "/messages/{message_id}/translate",
    dependencies=[Depends(translate_rate_limit)],
    response_model=TranslatedMessage,
    summary="Read a message in your own language",
)
async def translate_message(
    message_id: str,
    body: TranslateRequest,
    service: ServiceDep,
    user_id: CurrentUserId,
) -> TranslatedMessage:
    return await service.translate(
        message_id=message_id, user_id=user_id, target_language=body.target_language
    )


@router.post(
    "/messages/{message_id}/speak",
    dependencies=[Depends(speak_rate_limit)],
    response_model=SpokenMessage,
    summary="Have a message read aloud",
)
async def speak_message(
    message_id: str,
    body: SpeakRequest,
    service: ServiceDep,
    settings: SettingsDep,
    user_id: CurrentUserId,
) -> SpokenMessage:
    # The voice is chosen per language: the engine that reads Telugu is not
    # necessarily the one that reads Hindi.
    target = languages.normalise(body.target_language or settings.default_language)
    return await service.speak(
        message_id=message_id,
        user_id=user_id,
        tts=get_tts_provider(target),
        target_language=body.target_language,
        translate_first=body.translate_first,
    )

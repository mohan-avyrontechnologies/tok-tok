"""Translation and read-back.

Two things a reader can ask of a message that is not in their language: show
it to me in mine, and read it to me. Both are per-reader, both are paid for
per call, and both are cached — a group message gets opened by everyone in the
group, and translating the same sentence ten times is ten times the cost for
one result.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.config import Settings
from toktok.core import languages
from toktok.core.errors import NotFoundError, ValidationError
from toktok.db.models import Message, MessageTranslation, User, VoiceNote
from toktok.logging import get_logger
from toktok.modules.conversations.service import ConversationService
from toktok.modules.speech.schemas import SpokenMessage, TranslatedMessage
from toktok.providers.interfaces import StorageProvider, TranslationProvider, TtsProvider

log = get_logger(__name__)

SPEECH_PREFIX = "speech"
MAX_SPEAKABLE_CHARS = 2000

#: What to call a stored clip, by what it actually is.
#:
#: The key used to end in `.ogg` unconditionally, which was true of nothing: the
#: stub produced no audio at all, so no object was ever written, and the first
#: real engine returns WAV. An extension that disagrees with the bytes is not
#: fatal — storage serves the media type it was given, and players trust that —
#: but it is a file whose name lies, and the next person to debug a playback
#: problem starts from a false clue.
_EXTENSION_BY_MIME = {
    "audio/wav": "wav",
    "audio/mpeg": "mp3",
    "audio/ogg": "ogg",
    "audio/flac": "flac",
    "audio/aac": "aac",
    "audio/basic": "au",
}


def speech_key(message_id: str, language: str, mime_type: str) -> str:
    """Where this message's audio lives, in this language, in this format.

    Deterministic, so the same message in the same language is synthesised once
    however many people ask for it — and format-aware, so changing the codec
    does not serve WAV bytes from a file called `.ogg`. An unrecognised type
    falls back to `bin` rather than raising: an odd extension is worth less than
    a read-back that fails.
    """
    extension = _EXTENSION_BY_MIME.get(mime_type, "bin")
    return f"{SPEECH_PREFIX}/{message_id}/{language}.{extension}"


class SpeechService:
    def __init__(
        self,
        db: AsyncSession,
        settings: Settings,
        translator: TranslationProvider,
        storage: StorageProvider,
    ) -> None:
        self.db = db
        self.settings = settings
        self.translator = translator
        self.storage = storage
        self.conversations = ConversationService(db)

    # -- reading ----------------------------------------------------------
    async def _readable_message(self, message_id: str, user_id: str) -> Message:
        message = await self.db.scalar(select(Message).where(Message.id == message_id))
        if message is None:
            raise NotFoundError("That message does not exist.")
        # Same authorisation as reading it in the first place: translating is
        # still reading.
        await self.conversations.require_member(message.conversation_id, user_id)
        return message

    async def _preferred_language(self, user_id: str) -> str:
        user = await self.db.scalar(select(User).where(User.id == user_id))
        return languages.normalise(user.preferred_language if user else None)

    @staticmethod
    def _source_text(message: Message, note: VoiceNote | None) -> str:
        """What there is to translate or speak.

        A voice message has no body — its words are the transcript, once one
        exists.
        """
        if message.body:
            return message.body
        if note is not None and note.transcript:
            return note.transcript
        return ""

    async def _voice_note(self, message: Message) -> VoiceNote | None:
        if message.type != "voice":
            return None
        note: VoiceNote | None = await self.db.scalar(
            select(VoiceNote).where(VoiceNote.message_id == message.id)
        )
        return note

    # -- translation ------------------------------------------------------
    async def translate(
        self, *, message_id: str, user_id: str, target_language: str | None = None
    ) -> TranslatedMessage:
        message = await self._readable_message(message_id, user_id)
        target = languages.normalise(target_language or await self._preferred_language(user_id))

        note = await self._voice_note(message)
        source_text = self._source_text(message, note)
        if not source_text:
            raise ValidationError("There is nothing to translate in that message.")

        # What this was written in, if anybody said. The voice note's own
        # language wins: it is what the recogniser actually heard, and a
        # speaker reading Tok-Tok in English may still have said a sentence
        # in Telugu. `messages.language` is the fallback and the only source
        # a typed message has ever had — before that column existed this was
        # always None for typed text, so the short-circuit below could never
        # fire and a reader could be sent through a model to be handed back
        # their own words.
        declared_source = (note.language if note and note.language else None) or message.language

        # Already in the reader's language: nothing to do, and saying so beats
        # a round trip that can only make the text worse.
        if declared_source and languages.same_language(declared_source, target):
            return TranslatedMessage(
                message_id=message.id,
                language=target,
                source_language=languages.normalise(declared_source),
                text=source_text,
                provider="none",
                cached=False,
                translated=False,
            )

        cached = await self.db.scalar(
            select(MessageTranslation).where(
                MessageTranslation.message_id == message.id,
                MessageTranslation.language == target,
            )
        )
        if cached is not None:
            return TranslatedMessage(
                message_id=message.id,
                language=target,
                source_language=cached.source_language,
                text=cached.text,
                provider=cached.provider,
                cached=True,
                translated=True,
            )

        result = await self.translator.translate(
            source_text, target_language=target, source_language=declared_source
        )

        # ON CONFLICT DO NOTHING: two readers opening a group message at the
        # same moment both translate it, and the second insert must not fail.
        await self.db.execute(
            pg_insert(MessageTranslation)
            .values(
                message_id=message.id,
                language=target,
                text=result.text,
                source_language=result.source_language,
                provider=result.provider,
            )
            .on_conflict_do_nothing(index_elements=["message_id", "language"])
        )
        await self.db.flush()

        log.info(
            "speech.translated",
            message_id=message.id,
            target=target,
            provider=result.provider,
        )
        return TranslatedMessage(
            message_id=message.id,
            language=target,
            source_language=result.source_language,
            text=result.text,
            provider=result.provider,
            cached=False,
            translated=True,
        )

    # -- read-back --------------------------------------------------------
    async def speak(
        self,
        *,
        message_id: str,
        user_id: str,
        tts: TtsProvider,
        target_language: str | None = None,
        translate_first: bool = True,
    ) -> SpokenMessage:
        """Read a message aloud, in the reader's language.

        Translating before speaking is the point: reading Telugu text with an
        English voice produces something nobody can follow.
        """
        message = await self._readable_message(message_id, user_id)
        target = languages.normalise(target_language or await self._preferred_language(user_id))

        note = await self._voice_note(message)
        text = self._source_text(message, note)
        if not text:
            raise ValidationError("There is nothing to read in that message.")

        if translate_first:
            translated = await self.translate(
                message_id=message_id, user_id=user_id, target_language=target
            )
            text = translated.text

        if len(text) > MAX_SPEAKABLE_CHARS:
            # Synthesis is priced per character and a long document read aloud
            # is not something anyone listens to.
            raise ValidationError("That message is too long to read aloud.")

        # Asked of the provider, not of the clip: there is no clip yet, and the
        # whole point of the next line is to avoid making one.
        storage_key = speech_key(message.id, target, tts.mime_type)
        existing = await self.storage.head_object(storage_key=storage_key)
        if existing is not None and existing.size_bytes > 0:
            return SpokenMessage(
                message_id=message.id,
                language=target,
                url=await self.storage.presign_download(storage_key=storage_key),
                duration_ms=0,
                provider=tts.name,
                available=True,
                cached=True,
            )

        speech = await tts.synthesize(text, language=target)
        if not speech.audio:
            # The stub produces no audio. Saying so is better than handing
            # back a link to an empty file and letting the player fail.
            return SpokenMessage(
                message_id=message.id,
                language=target,
                url=None,
                duration_ms=0,
                provider=tts.name,
                available=False,
                cached=False,
            )

        await self.storage.put_object(
            storage_key=storage_key, data=speech.audio, mime_type=speech.mime_type
        )
        log.info("speech.spoken", message_id=message.id, language=target, provider=tts.name)

        return SpokenMessage(
            message_id=message.id,
            language=target,
            url=await self.storage.presign_download(storage_key=storage_key),
            duration_ms=speech.duration_ms,
            provider=tts.name,
            available=True,
            cached=False,
        )

"""Sarvam AI: speech in, meaning out — and words back out as speech.

Two adapters, two models, one subscription key. ``SarvamAsrProvider`` hears
(Saaras) and ``SarvamTtsProvider`` speaks (Bulbul). They share nothing but the
base URL, the key and the timeout, and are kept in one file because what has
to stay true of both is that the vendor is only known here.

That shared key is the reason reading a message aloud needed no second vendor
and no second account: the key already configured for transcription serves
synthesis too.

The endpoint the recogniser uses is ``/speech-to-text-translate`` (the Saaras
family), not ``/speech-to-text``. That is the load-bearing decision in this
file, and it is worth being explicit about why.

Transcribing and then translating is two calls, two failure modes, and a
word-for-word result — the Telugu sentence "Abhilash ki cheppu login logic
ivala complete cheyyali" transcribed and then run through a translator comes
back as something like "Abhilash to tell login logic today complete should
do". Speech *translation* goes from audio to English meaning in one pass, and
produces a sentence a person would actually write. Since Tok-Tok never shows
the speaker's own words back to them and never sends them to a recipient,
there is nothing the intermediate transcript would be used for.

So the regional-language text is never fetched, which is a stronger guarantee
than fetching it and remembering not to display it.

Nothing outside this module imports an HTTP client for Sarvam, and nothing
outside ``providers/`` knows Sarvam exists.
"""

from __future__ import annotations

import base64
import binascii
import struct

import httpx

from toktok.config import Settings
from toktok.core import languages
from toktok.core.errors import ProviderError
from toktok.logging import get_logger
from toktok.providers.interfaces import Speech, Transcript

log = get_logger(__name__)

# What Sarvam accepts. Anything else is re-labelled rather than rejected here
# — the service layer has already checked the type against the media rules,
# and a container Sarvam does not recognise is its error to report, not ours
# to guess at.
_EXTENSION_BY_MIME = {
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/wave": "wav",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/mp4": "mp4",
    "audio/m4a": "m4a",
    "audio/x-m4a": "m4a",
    "audio/aac": "aac",
    "audio/ogg": "ogg",
    "audio/opus": "opus",
    "audio/webm": "webm",
    "audio/flac": "flac",
}


class SarvamAsrProvider:
    """Speech to English meaning, via Sarvam's Saaras model."""

    name = "sarvam"

    def __init__(self, settings: Settings) -> None:
        if not settings.sarvam_api_key:
            # Raised at construction, so a deployment that selects this driver
            # without a key fails while starting up and names the setting —
            # rather than accepting recordings and failing one at a time.
            raise ProviderError(
                "TOKTOK_SARVAM_API_KEY is not set, but TOKTOK_ASR_DRIVER is 'sarvam'."
            )
        self._key = settings.sarvam_api_key
        self._base_url = settings.sarvam_base_url.rstrip("/")
        self._model = settings.sarvam_stt_model
        self._timeout = settings.sarvam_timeout_seconds

    async def transcribe(
        self,
        audio: bytes,
        *,
        mime_type: str,
        language_hint: str | None = None,
        phrase_hints: list[str] | None = None,
    ) -> Transcript:
        """Return what was said, rendered in English.

        ``language_hint`` is accepted to satisfy the protocol but not sent:
        Saaras identifies the spoken language itself, and a speaker whose app
        is set to English may still say a sentence in Telugu. Trusting the app
        setting over the audio would mis-handle exactly the code-mixed case
        this product exists for.
        """
        files = {"file": (self._filename(mime_type), audio, mime_type or "audio/wav")}
        data: dict[str, str] = {"model": self._model}

        # Contact names, handed over as a prompt. Proper nouns are where a
        # general model fails hardest — "Abhilash" is in no training set —
        # and this is the one lever the API offers over that.
        if phrase_hints:
            data["prompt"] = self._prompt(phrase_hints)

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(
                    f"{self._base_url}/speech-to-text-translate",
                    headers={"api-subscription-key": self._key},
                    files=files,
                    data=data,
                )
        except httpx.HTTPError as exc:
            # The exception text can carry the URL but never the key, which is
            # only ever in a header.
            log.warning("sarvam.unreachable", error=type(exc).__name__)
            raise ProviderError("Could not reach the speech service. Try again.") from exc

        if response.status_code != 200:
            # Logged without the body by default: it is the vendor's error
            # prose and may echo the request back.
            log.warning("sarvam.rejected", status=response.status_code)
            raise ProviderError(self._message_for(response.status_code))

        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("The speech service returned something unreadable.") from exc

        english = str(payload.get("transcript") or "").strip()
        spoken = languages.normalise(payload.get("language_code"))

        # Language identification confidence, not word confidence — Sarvam
        # reports how sure it is about *which language* was spoken. Kept for
        # the audit trail; deliberately not presented to the speaker as
        # though it said anything about accuracy.
        probability = payload.get("language_probability")
        confidence = float(probability) if isinstance(probability, (int, float)) else 0.0

        log.info(
            "sarvam.transcribed",
            spoken_language=spoken,
            characters=len(english),
            language_probability=round(confidence, 3),
            bytes=len(audio),
        )

        return Transcript(
            text=english,
            language=spoken,
            confidence=confidence,
            # Saaras does not report duration and the container is not always
            # one we can cheaply parse. Zero is honest; the interface does not
            # depend on it.
            duration_ms=0,
            words=[],
            # Never fetched: see the module docstring.
            source_text=None,
        )

    @staticmethod
    def _filename(mime_type: str) -> str:
        """Sarvam infers the container from the filename, so it must be right."""
        extension = _EXTENSION_BY_MIME.get((mime_type or "").split(";")[0].strip().lower(), "wav")
        return f"utterance.{extension}"

    @staticmethod
    def _prompt(phrase_hints: list[str]) -> str:
        """Names to bias recognition toward, as a short comma-separated list.

        Bounded again here even though the caller already caps it: this string
        goes into a request body, and a caller changing its own limit should
        not be able to lengthen a vendor payload without noticing.
        """
        names = ", ".join(phrase_hints[:100])
        return f"The speaker may mention these names: {names}."

    @staticmethod
    def _message_for(status: int) -> str:
        """A sentence the speaker can act on, per failure class."""
        if status in (401, 403):
            return "The speech service rejected our credentials."
        if status == 429:
            return "The speech service is busy. Try again in a moment."
        if status >= 500:
            return "The speech service is unavailable. Try again shortly."
        return "That recording could not be read. Try recording again."


# ---------------------------------------------------------------------------
# Synthesis
# ---------------------------------------------------------------------------
#: What Bulbul will return, and what to call it afterwards.
#:
#: The media type matters twice over: it is what object storage serves the file
#: as, and — because the stored key carries the extension — it decides where the
#: file is looked for next time. A codec whose type is guessed wrong is a
#: message that silently will not play.
_MIME_BY_CODEC = {
    "wav": "audio/wav",
    "mp3": "audio/mpeg",
    "opus": "audio/ogg",
    "flac": "audio/flac",
    "aac": "audio/aac",
    "linear16": "audio/wav",
    "mulaw": "audio/basic",
    "alaw": "audio/basic",
}

#: Languages Bulbul will read, of the ones this product defines.
#:
#: Bulbul speaks eleven; the registry defines three. The intersection is
#: checked rather than assumed because `language_code` is an enum on Sarvam's
#: side — an unsupported tag is a 400 describing a field, not a sentence
#: anybody can act on, so it is refused here with one that is.
_SPEAKABLE = frozenset({"en-IN", "hi-IN", "te-IN"})

#: bulbul:v3's own ceiling. The service already refuses anything over 2000
#: characters (`MAX_SPEAKABLE_CHARS`), so this is the vendor's limit rather than
#: the product's, and reaching it means that constant moved.
MAX_TTS_CHARS = 2500


def _wav_duration_ms(audio: bytes) -> int:
    """How long this WAV actually is, or 0 when it cannot be known.

    Bulbul does not report duration, and the alternative to reading it off the
    header is sending 0 — which is honest but leaves a player with no progress
    bar until it has buffered the whole clip.

    Deliberately tolerant. Every failure here returns 0 rather than raising: a
    duration is a nicety, and refusing to hand back audio that plays perfectly
    well because its header was laid out unusually would be the wrong trade.
    `struct.error`, a short file, a non-WAV codec and a zero sample rate all
    land in the same place.
    """
    if len(audio) < 44 or audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
        return 0
    try:
        offset = 12
        rate = channels = bits = 0
        while offset + 8 <= len(audio):
            chunk = audio[offset : offset + 4]
            (size,) = struct.unpack_from("<I", audio, offset + 4)
            body = offset + 8
            if chunk == b"fmt " and size >= 16:
                channels, rate = struct.unpack_from("<HI", audio, body + 2)
                (bits,) = struct.unpack_from("<H", audio, body + 14)
            elif chunk == b"data":
                if not (rate and channels and bits):
                    return 0
                frames = size / (channels * (bits / 8))
                return int(frames / rate * 1000)
            # Chunks are word-aligned: an odd length carries a pad byte that is
            # not counted in `size`, and ignoring it walks the parse off course.
            offset = body + size + (size % 2)
    except (struct.error, ZeroDivisionError, ValueError):
        return 0
    return 0


class SarvamTtsProvider:
    """A message read aloud, via Sarvam's Bulbul model.

    One call, one clip. The text has already been translated into the reader's
    language by the time it arrives here — ``SpeechService.speak`` does that
    first, because reading Telugu words with an English voice produces
    something nobody can follow.
    """

    name = "sarvam"

    def __init__(self, settings: Settings) -> None:
        if not settings.sarvam_api_key:
            # At construction, like the recogniser: a deployment that selects
            # this driver without a key should fail where the setting can be
            # named, not one listener at a time.
            raise ProviderError(
                "TOKTOK_SARVAM_API_KEY is not set, but TOKTOK_TTS_DRIVER is 'sarvam'."
            )
        self._key = settings.sarvam_api_key
        self._base_url = settings.sarvam_base_url.rstrip("/")
        self._model = settings.sarvam_tts_model
        self._speaker = settings.sarvam_tts_speaker
        self._codec = settings.sarvam_tts_codec
        self._sample_rate = settings.sarvam_tts_sample_rate
        self._timeout = settings.sarvam_timeout_seconds

        if self._codec not in _MIME_BY_CODEC:
            # Refused at construction rather than sent: an unknown codec would
            # come back as audio nothing could label, be stored under a media
            # type we guessed, and fail in the player.
            raise ProviderError(
                f"TOKTOK_SARVAM_TTS_CODEC is {self._codec!r}, which is not a codec "
                f"Bulbul returns. One of: {', '.join(sorted(_MIME_BY_CODEC))}."
            )

    @property
    def mime_type(self) -> str:
        """What this provider's audio will be. Read before anything is spoken.

        Exposed because the storage key is derived from it, and the key has to
        be known to *look* for a cached clip — before there is a `Speech` object
        to ask.
        """
        return _MIME_BY_CODEC[self._codec]

    async def synthesize(self, text: str, *, language: str, voice: str | None = None) -> Speech:
        """Read this text in this language.

        ``voice`` is the caller's override. Absent, the language registry's
        ``tts_voice`` decides, and absent that the configured default — so
        "Telugu should be read by somebody else" is an entry in
        ``core/languages.py`` rather than a branch in here.
        """
        spoken = text.strip()
        if not spoken:
            # Nothing to say. Returned rather than raised so the caller's
            # "synthesis produced nothing" path handles it, which is the same
            # path the stub exercises.
            return Speech(audio=b"", mime_type=self.mime_type, duration_ms=0)

        target = languages.normalise(language)
        if target not in _SPEAKABLE:
            raise ProviderError(f"{languages.get(target).name} cannot be read aloud yet.")

        if len(spoken) > MAX_TTS_CHARS:
            raise ProviderError("That message is too long to read aloud.")

        speaker = voice or languages.get(target).tts_voice or self._speaker
        payload = {
            "text": spoken,
            "language_code": target,
            "model": self._model,
            "speaker": speaker,
            "output_audio_codec": self._codec,
            "speech_sample_rate": self._sample_rate,
        }

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(
                    f"{self._base_url}/text-to-speech",
                    headers={"api-subscription-key": self._key},
                    json=payload,
                )
        except httpx.HTTPError as exc:
            log.warning("sarvam.tts_unreachable", error=type(exc).__name__)
            raise ProviderError("Could not reach the speech service. Try again.") from exc

        if response.status_code != 200:
            log.warning("sarvam.tts_rejected", status=response.status_code)
            raise ProviderError(self._message_for(response.status_code))

        try:
            body = response.json()
        except ValueError as exc:
            raise ProviderError("The speech service returned something unreadable.") from exc

        clips = body.get("audios")
        if not isinstance(clips, list) or not clips or not isinstance(clips[0], str):
            # One text in, one clip out. An empty list is the shape a caller
            # would read as silence, so it is named instead.
            raise ProviderError("The speech service returned no audio.")

        try:
            audio = base64.b64decode(clips[0], validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ProviderError("The speech service returned audio we could not decode.") from exc

        if not audio:
            raise ProviderError("The speech service returned no audio.")

        duration = _wav_duration_ms(audio) if self.mime_type == "audio/wav" else 0
        log.info(
            "sarvam.spoken",
            language=target,
            speaker=speaker,
            model=self._model,
            codec=self._codec,
            # Lengths and bytes, never the text: this is somebody's message.
            characters=len(spoken),
            audio_bytes=len(audio),
            duration_ms=duration,
        )
        return Speech(audio=audio, mime_type=self.mime_type, duration_ms=duration)

    @staticmethod
    def _message_for(status: int) -> str:
        """A sentence the listener can act on, per failure class."""
        if status in (401, 403):
            return "The speech service rejected our credentials."
        if status == 429:
            return "The speech service is busy. Try again in a moment."
        if status >= 500:
            return "The speech service is unavailable. Try again shortly."
        return "That message could not be read aloud."

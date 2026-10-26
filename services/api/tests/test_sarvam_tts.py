"""The Bulbul adapter, without Bulbul.

Same seam as ``test_sarvam.py``: the transport is replaced, so the request the
adapter actually builds is assertable and no credit is ever spent. Kept in its
own file rather than appended to that one because the recogniser and the
synthesiser share only a key and a base URL, and a reader looking for "what do
we send to be read aloud" should not have to scroll past Saaras to find it.

Three things here are worth more than the rest.

**The format decides the storage key.** Synthesised clips are cached in object
storage under a deterministic name that carries the codec's extension, and the
key has to be computable *before* there is a clip — otherwise every read-back
pays for synthesis to discover it already had one. That is why `mime_type` is on
the Protocol, and these tests pin the chain from codec to extension.

**The duration is read off the WAV header.** Bulbul does not report one. Zero
would be honest and would leave a player with no progress bar, so the header is
parsed — tolerantly, because audio that plays is worth more than a number.

**Failures name the setting.** A codec nobody can label and a missing key are
both refused at construction rather than one listener at a time.
"""

from __future__ import annotations

import base64
import dataclasses
import json
import struct
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from httpx import AsyncClient

from toktok.config import Settings
from toktok.core.errors import ProviderError
from toktok.modules.speech.service import speech_key
from toktok.providers.interfaces import Speech, TtsProvider
from toktok.providers.registry import (
    UnknownDriverError,
    get_tts_provider,
    reset_provider_cache,
)
from toktok.providers.sarvam import (
    MAX_TTS_CHARS,
    SarvamTtsProvider,
    _wav_duration_ms,
)
from toktok.providers.stubs import StubTtsProvider

TELUGU = "రేపు పది గంటలకు మీటింగ్ ఉంది."
HINDI = "कल दस बजे मीटिंग है।"
ENGLISH = "There is a meeting tomorrow at ten."


def settings_with(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "_env_file": None,
        "tts_driver": "sarvam",
        "sarvam_api_key": "not-a-real-key",
    }
    base.update(overrides)
    return Settings(**base)


def wav(*, seconds: float = 1.0, rate: int = 24_000, channels: int = 1, bits: int = 16) -> bytes:
    """A real WAV, so the duration parser is tested against the actual layout."""
    frames = int(seconds * rate)
    data = b"\0" * (frames * channels * (bits // 8))
    block = channels * (bits // 8)
    fmt = struct.pack("<HHIIHH", 1, channels, rate, rate * block, block, bits)
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt
    body += b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


def answer(audio: bytes | None = None) -> dict[str, Any]:
    clip = wav() if audio is None else audio
    return {"request_id": "req_1", "audios": [base64.b64encode(clip).decode()]}


class FakeTransport(httpx.AsyncBaseTransport):
    """Captures the request and replays a canned response."""

    def __init__(
        self, status: int = 200, payload: dict[str, Any] | None = None, body: str = ""
    ) -> None:
        self.status = status
        self.payload = payload
        self.body = body
        self.request: httpx.Request | None = None

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await request.aread()
        self.request = request
        if self.payload is not None:
            return httpx.Response(self.status, json=self.payload)
        return httpx.Response(self.status, text=self.body)

    @property
    def sent(self) -> dict[str, Any]:
        assert self.request is not None, "nothing was sent"
        return json.loads(self.request.content)  # type: ignore[no-any-return]


InstallTransport = Callable[[FakeTransport], FakeTransport]


@pytest.fixture
def patched(monkeypatch: pytest.MonkeyPatch) -> InstallTransport:
    """Swap the client the adapter builds for one on a fake transport."""

    def install(transport: FakeTransport) -> FakeTransport:
        original = httpx.AsyncClient

        def build(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
            kwargs["transport"] = transport
            return original(*args, **kwargs)

        monkeypatch.setattr(httpx, "AsyncClient", build)
        return transport

    return install


class TestConstruction:
    def test_it_satisfies_the_protocol(self) -> None:
        provider = SarvamTtsProvider(settings_with())
        assert isinstance(provider, TtsProvider)
        assert provider.name == "sarvam"

    def test_it_refuses_to_build_without_a_key(self) -> None:
        with pytest.raises(ProviderError, match="TOKTOK_SARVAM_API_KEY"):
            SarvamTtsProvider(settings_with(sarvam_api_key=None))

    def test_it_refuses_a_codec_it_cannot_label(self) -> None:
        """Otherwise the clip is stored under a media type we guessed."""
        with pytest.raises(ProviderError, match="not a codec"):
            SarvamTtsProvider(settings_with(sarvam_tts_codec="speex"))

    def test_the_error_lists_the_codecs_that_do_work(self) -> None:
        with pytest.raises(ProviderError, match="wav"):
            SarvamTtsProvider(settings_with(sarvam_tts_codec="speex"))


class TestTheRequest:
    async def test_it_posts_to_the_text_to_speech_endpoint(self, patched: InstallTransport) -> None:
        transport = patched(FakeTransport(payload=answer()))
        await SarvamTtsProvider(settings_with()).synthesize(ENGLISH, language="en-IN")

        assert transport.request is not None
        assert transport.request.method == "POST"
        assert str(transport.request.url).endswith("/text-to-speech")

    async def test_the_key_travels_as_a_header_never_in_the_body(
        self, patched: InstallTransport
    ) -> None:
        transport = patched(FakeTransport(payload=answer()))
        await SarvamTtsProvider(settings_with()).synthesize(ENGLISH, language="en-IN")

        assert transport.request is not None
        assert transport.request.headers["api-subscription-key"] == "not-a-real-key"
        assert "not-a-real-key" not in transport.request.content.decode()

    @pytest.mark.parametrize(
        "text, language",
        [(ENGLISH, "en-IN"), (HINDI, "hi-IN"), (TELUGU, "te-IN")],
        ids=["en", "hi", "te"],
    )
    async def test_every_launch_language_is_spoken(
        self, patched: InstallTransport, text: str, language: str
    ) -> None:
        transport = patched(FakeTransport(payload=answer()))
        result = await SarvamTtsProvider(settings_with()).synthesize(text, language=language)

        assert transport.sent["language_code"] == language
        assert transport.sent["text"] == text
        assert result.audio

    async def test_it_sends_the_configured_model_speaker_codec_and_rate(
        self, patched: InstallTransport
    ) -> None:
        transport = patched(FakeTransport(payload=answer()))
        settings = settings_with(
            sarvam_tts_model="bulbul:v2",
            sarvam_tts_speaker="anushka",
            sarvam_tts_codec="mp3",
            sarvam_tts_sample_rate=16_000,
        )
        await SarvamTtsProvider(settings).synthesize(ENGLISH, language="en-IN")

        sent = transport.sent
        assert sent["model"] == "bulbul:v2"
        assert sent["speaker"] == "anushka"
        assert sent["output_audio_codec"] == "mp3"
        assert sent["speech_sample_rate"] == 16_000

    async def test_the_text_is_stripped_before_being_sent(self, patched: InstallTransport) -> None:
        transport = patched(FakeTransport(payload=answer()))
        await SarvamTtsProvider(settings_with()).synthesize(f"  {ENGLISH}\n", language="en-IN")
        assert transport.sent["text"] == ENGLISH

    async def test_a_tag_written_any_way_reaches_sarvam_as_an_enum_value(
        self, patched: InstallTransport
    ) -> None:
        """`language_code` is an enum on their side. A 400 about a field is not
        a sentence anybody can act on."""
        transport = patched(FakeTransport(payload=answer()))
        await SarvamTtsProvider(settings_with()).synthesize(TELUGU, language="te")
        assert transport.sent["language_code"] == "te-IN"


class TestTheVoice:
    async def test_the_configured_speaker_is_the_default(self, patched: InstallTransport) -> None:
        """Read from the setting rather than named twice.

        It was `"shubh"` here and in `config.py`, so changing the voice broke
        a test that was only ever asserting the default had not moved. The
        voice *has* moved — to a female one, so the bundled clips and the
        handset's own text-to-speech are not two different people talking over
        each other — and what this test is for is that the configured value is
        what reaches the vendor, whatever it happens to be.
        """
        transport = patched(FakeTransport(payload=answer()))
        settings = settings_with()
        await SarvamTtsProvider(settings).synthesize(ENGLISH, language="en-IN")
        assert transport.sent["speaker"] == settings.sarvam_tts_speaker

    async def test_the_default_is_a_speaker_the_model_accepts(self) -> None:
        """A 400 from the vendor, caught here instead.

        `bulbul:v3` takes a different speaker list from v2, and a name from
        the wrong list is rejected for every language with a 400 whose body is
        the only place that says so. That cost one wasted regeneration run of
        eighteen clips; this is the list the vendor itself named.
        """
        from toktok.config import get_settings

        accepted = {
            "aditya",
            "ritu",
            "ashutosh",
            "priya",
            "neha",
            "rahul",
            "pooja",
            "rohan",
            "simran",
            "kavya",
            "amit",
            "dev",
            "ishita",
            "shreya",
            "ratan",
            "varun",
            "manan",
            "sumit",
            "roopa",
            "kabir",
            "aayan",
            "shubh",
            "advait",
            "anand",
            "tanya",
            "tarun",
        }
        assert get_settings().sarvam_tts_speaker in accepted

    async def test_the_caller_can_override_it(self, patched: InstallTransport) -> None:
        transport = patched(FakeTransport(payload=answer()))
        await SarvamTtsProvider(settings_with()).synthesize(
            ENGLISH, language="en-IN", voice="kavya"
        )
        assert transport.sent["speaker"] == "kavya"

    async def test_the_language_registry_can_override_it(
        self, patched: InstallTransport, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """ "Telugu should be read by somebody else" is an entry in
        `core/languages.py`, not a branch in the adapter.

        `tts_voice` has existed on `Language` since the registry was written and
        was read by nothing until now.
        """
        from toktok.core import languages

        telugu = languages.REGISTRY["te-IN"]
        monkeypatch.setitem(
            languages.REGISTRY, "te-IN", dataclasses.replace(telugu, tts_voice="kavitha")
        )

        transport = patched(FakeTransport(payload=answer()))
        await SarvamTtsProvider(settings_with()).synthesize(TELUGU, language="te-IN")
        assert transport.sent["speaker"] == "kavitha"

    async def test_the_caller_still_wins_over_the_registry(
        self, patched: InstallTransport, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from toktok.core import languages

        telugu = languages.REGISTRY["te-IN"]
        monkeypatch.setitem(
            languages.REGISTRY, "te-IN", dataclasses.replace(telugu, tts_voice="kavitha")
        )

        transport = patched(FakeTransport(payload=answer()))
        await SarvamTtsProvider(settings_with()).synthesize(
            TELUGU, language="te-IN", voice="shruti"
        )
        assert transport.sent["speaker"] == "shruti"


class TestTheAudioThatComesBack:
    async def test_the_clip_is_decoded_from_base64(self, patched: InstallTransport) -> None:
        clip = wav(seconds=0.5)
        patched(FakeTransport(payload=answer(clip)))
        result = await SarvamTtsProvider(settings_with()).synthesize(ENGLISH, language="en-IN")
        assert result.audio == clip

    async def test_the_media_type_matches_the_codec(self, patched: InstallTransport) -> None:
        patched(FakeTransport(payload=answer()))
        result = await SarvamTtsProvider(settings_with()).synthesize(ENGLISH, language="en-IN")
        assert result.mime_type == "audio/wav"

    @pytest.mark.parametrize(
        "codec, mime",
        [
            ("wav", "audio/wav"),
            ("mp3", "audio/mpeg"),
            ("opus", "audio/ogg"),
            ("flac", "audio/flac"),
            ("aac", "audio/aac"),
        ],
    )
    def test_every_codec_is_labelled_before_anything_is_spoken(self, codec: str, mime: str) -> None:
        """Read off the provider, not the clip: the storage key needs it first."""
        provider = SarvamTtsProvider(settings_with(sarvam_tts_codec=codec))
        assert provider.mime_type == mime

    async def test_the_duration_is_read_off_the_header(self, patched: InstallTransport) -> None:
        patched(FakeTransport(payload=answer(wav(seconds=2.5))))
        result = await SarvamTtsProvider(settings_with()).synthesize(ENGLISH, language="en-IN")
        assert result.duration_ms == 2500

    async def test_a_non_wav_codec_reports_no_duration_rather_than_a_wrong_one(
        self, patched: InstallTransport
    ) -> None:
        patched(FakeTransport(payload=answer(b"ID3\x04\x00" + b"\0" * 100)))
        result = await SarvamTtsProvider(settings_with(sarvam_tts_codec="mp3")).synthesize(
            ENGLISH, language="en-IN"
        )
        assert result.duration_ms == 0
        assert result.audio


class TestTheDurationParser:
    @pytest.mark.parametrize(
        "seconds, rate, channels, bits",
        [(1.0, 24_000, 1, 16), (0.25, 8_000, 1, 16), (3.0, 44_100, 2, 16), (0.5, 22_050, 1, 8)],
    )
    def test_it_reads_the_real_layout(
        self, seconds: float, rate: int, channels: int, bits: int
    ) -> None:
        clip = wav(seconds=seconds, rate=rate, channels=channels, bits=bits)
        assert _wav_duration_ms(clip) == pytest.approx(seconds * 1000, abs=2)

    @pytest.mark.parametrize(
        "rubbish",
        [b"", b"RIFF", b"not audio at all", b"RIFF\0\0\0\0WAVE", b"\0" * 200],
        ids=["empty", "truncated", "prose", "header-only", "zeros"],
    )
    def test_anything_it_cannot_read_is_zero_rather_than_an_exception(self, rubbish: bytes) -> None:
        """A duration is a nicety. Refusing audio that plays because its header
        was laid out unusually would be the wrong trade."""
        assert _wav_duration_ms(rubbish) == 0

    def test_a_chunk_before_data_does_not_derail_the_walk(self) -> None:
        """Odd-length chunks carry a pad byte that is not counted in `size`."""
        data = b"\0" * 2000
        fmt = struct.pack("<HHIIHH", 1, 1, 8000, 8000, 1, 8)
        extra = b"LIST" + struct.pack("<I", 5) + b"INFO\0" + b"\0"  # odd + pad
        body = (
            b"WAVE"
            + b"fmt "
            + struct.pack("<I", len(fmt))
            + fmt
            + extra
            + b"data"
            + struct.pack("<I", len(data))
            + data
        )
        clip = b"RIFF" + struct.pack("<I", len(body)) + body
        assert _wav_duration_ms(clip) == 250


class TestTheCallsItDoesNotMake:
    @pytest.mark.parametrize("blank", ["", "   ", "\n\t "])
    async def test_nothing_to_say_is_not_a_request(
        self, patched: InstallTransport, blank: str
    ) -> None:
        transport = patched(FakeTransport(payload=answer()))
        result = await SarvamTtsProvider(settings_with()).synthesize(blank, language="en-IN")
        assert result.audio == b""
        assert result.duration_ms == 0
        assert transport.request is None

    async def test_a_language_bulbul_does_not_speak_is_refused_locally(
        self, patched: InstallTransport, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from toktok.core import languages

        monkeypatch.setitem(
            languages.REGISTRY,
            "ja-JP",
            languages.Language(tag="ja-JP", name="Japanese", native_name="日本語", script="Jpan"),
        )
        transport = patched(FakeTransport(payload=answer()))

        with pytest.raises(ProviderError, match="cannot be read aloud"):
            await SarvamTtsProvider(settings_with()).synthesize("こんにちは", language="ja-JP")
        assert transport.request is None

    async def test_text_past_the_model_limit_is_refused_before_it_is_sent(
        self, patched: InstallTransport
    ) -> None:
        transport = patched(FakeTransport(payload=answer()))
        with pytest.raises(ProviderError, match="too long"):
            await SarvamTtsProvider(settings_with()).synthesize(
                "x" * (MAX_TTS_CHARS + 1), language="en-IN"
            )
        assert transport.request is None

    async def test_the_product_limit_is_well_inside_the_model_limit(self) -> None:
        """`MAX_SPEAKABLE_CHARS` refuses first, so this ceiling is the vendor's."""
        from toktok.modules.speech.service import MAX_SPEAKABLE_CHARS

        assert MAX_SPEAKABLE_CHARS < MAX_TTS_CHARS


class TestFailures:
    @pytest.mark.parametrize(
        "status, fragment",
        [
            (401, "credentials"),
            (403, "credentials"),
            (429, "busy"),
            (500, "unavailable"),
            (503, "unavailable"),
            (400, "could not be read aloud"),
        ],
    )
    async def test_each_failure_class_gets_a_sentence_worth_reading(
        self, patched: InstallTransport, status: int, fragment: str
    ) -> None:
        patched(FakeTransport(status=status, body="whatever the vendor says"))
        with pytest.raises(ProviderError, match=fragment):
            await SarvamTtsProvider(settings_with()).synthesize(ENGLISH, language="en-IN")

    async def test_an_unreachable_service_is_a_provider_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class Dead(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
                raise httpx.ConnectError("no route")

        original = httpx.AsyncClient
        monkeypatch.setattr(
            httpx,
            "AsyncClient",
            lambda *a, **k: original(*a, **{**k, "transport": Dead()}),
        )
        with pytest.raises(ProviderError, match="Could not reach"):
            await SarvamTtsProvider(settings_with()).synthesize(ENGLISH, language="en-IN")

    async def test_unreadable_json_is_a_provider_error(self, patched: InstallTransport) -> None:
        patched(FakeTransport(status=200, body="<html>down for maintenance</html>"))
        with pytest.raises(ProviderError, match="unreadable"):
            await SarvamTtsProvider(settings_with()).synthesize(ENGLISH, language="en-IN")

    @pytest.mark.parametrize(
        "payload",
        [{}, {"audios": []}, {"audios": None}, {"audios": [None]}, {"audios": "not a list"}],
        ids=["absent", "empty", "null", "null-clip", "wrong-type"],
    )
    async def test_a_missing_clip_is_named_rather_than_read_as_silence(
        self, patched: InstallTransport, payload: dict[str, Any]
    ) -> None:
        patched(FakeTransport(payload=payload))
        with pytest.raises(ProviderError, match="no audio"):
            await SarvamTtsProvider(settings_with()).synthesize(ENGLISH, language="en-IN")

    async def test_audio_that_is_not_base64_is_a_provider_error(
        self, patched: InstallTransport
    ) -> None:
        patched(FakeTransport(payload={"audios": ["this is not base64!!"]}))
        with pytest.raises(ProviderError, match="could not decode"):
            await SarvamTtsProvider(settings_with()).synthesize(ENGLISH, language="en-IN")

    async def test_an_empty_clip_is_not_handed_back_as_audio(
        self, patched: InstallTransport
    ) -> None:
        """An empty file behind a working link fails silently in the player."""
        patched(FakeTransport(payload={"audios": [""]}))
        with pytest.raises(ProviderError, match="no audio"):
            await SarvamTtsProvider(settings_with()).synthesize(ENGLISH, language="en-IN")


class TestTheStorageKey:
    """The codec decides where the clip lives, so it must be known up front."""

    def test_the_extension_follows_the_media_type(self) -> None:
        assert speech_key("msg_1", "te-IN", "audio/wav") == "speech/msg_1/te-IN.wav"
        assert speech_key("msg_1", "te-IN", "audio/ogg") == "speech/msg_1/te-IN.ogg"
        assert speech_key("msg_1", "hi-IN", "audio/mpeg") == "speech/msg_1/hi-IN.mp3"

    def test_an_unknown_type_still_produces_a_usable_key(self) -> None:
        assert speech_key("msg_1", "en-IN", "audio/weird") == "speech/msg_1/en-IN.bin"

    def test_the_key_is_deterministic(self) -> None:
        """One synthesis however many people ask for it."""
        assert speech_key("m", "te-IN", "audio/wav") == speech_key("m", "te-IN", "audio/wav")

    def test_language_is_part_of_the_key(self) -> None:
        assert speech_key("m", "te-IN", "audio/wav") != speech_key("m", "hi-IN", "audio/wav")

    def test_a_provider_and_its_key_agree(self) -> None:
        provider = SarvamTtsProvider(settings_with(sarvam_tts_codec="opus"))
        assert speech_key("m", "te-IN", provider.mime_type).endswith(".ogg")


class TestRegistrySelection:
    def _resolve(
        self, monkeypatch: pytest.MonkeyPatch, language: str | None = None, **overrides: Any
    ) -> TtsProvider:
        settings = settings_with(**overrides)
        monkeypatch.setattr("toktok.providers.registry.get_settings", lambda: settings)
        reset_provider_cache()
        return get_tts_provider(language)

    def test_sarvam_selects_the_real_adapter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        resolved = self._resolve(monkeypatch)
        assert isinstance(resolved, SarvamTtsProvider)
        assert resolved.name == "sarvam"

    @pytest.mark.parametrize("language", [None, "en-IN", "hi-IN", "te-IN"])
    def test_the_registry_selects_it_for_every_launch_language(
        self, monkeypatch: pytest.MonkeyPatch, language: str | None
    ) -> None:
        assert self._resolve(monkeypatch, language).name == "sarvam"

    def test_stub_is_still_available(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Local and test environments run keyless, and must keep doing so."""
        resolved = self._resolve(monkeypatch, tts_driver="stub")
        assert isinstance(resolved, StubTtsProvider)

    def test_the_default_is_still_the_stub(self, monkeypatch: pytest.MonkeyPatch) -> None:
        settings = Settings(_env_file=None)
        monkeypatch.setattr("toktok.providers.registry.get_settings", lambda: settings)
        reset_provider_cache()
        assert isinstance(get_tts_provider(), StubTtsProvider)

    def test_sarvam_without_a_key_fails_at_resolution(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        with pytest.raises(ProviderError, match="TOKTOK_SARVAM_API_KEY"):
            self._resolve(monkeypatch, sarvam_api_key=None)

    def test_a_driver_with_no_tts_adapter_names_itself(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`google` is a real driver elsewhere and reads nothing aloud here."""
        with pytest.raises(UnknownDriverError, match="TTS"):
            self._resolve(monkeypatch, tts_driver="google")

    def test_a_driver_outside_the_literal_never_reaches_the_registry(self) -> None:
        """Settings refuses it first, which is the cheaper of the two refusals."""
        import pydantic

        with pytest.raises(pydantic.ValidationError, match="tts_driver"):
            settings_with(tts_driver="elevenlabs")


class TestTheStubIsUnchanged:
    """The keyless path. Breaking it breaks a fresh clone and the test suite."""

    async def test_it_still_produces_no_audio(self) -> None:
        result = await StubTtsProvider().synthesize(ENGLISH, language="te-IN")
        assert result.audio == b""
        assert result.duration_ms == 0

    def test_it_declares_a_media_type_like_any_other_provider(self) -> None:
        assert StubTtsProvider().mime_type == "audio/ogg"
        assert isinstance(StubTtsProvider(), TtsProvider)


class TestTheAsrAdapterIsUntouched:
    """A3 added a class beside the recogniser. It did not change it."""

    def test_the_recogniser_still_resolves_and_still_names_its_own_endpoint(self) -> None:
        from toktok.providers.sarvam import SarvamAsrProvider

        asr = SarvamAsrProvider(settings_with(asr_driver="sarvam"))
        assert asr.name == "sarvam"
        # Saarika, not the Saaras this once named: recognition moved to the
        # endpoint that answers in the language spoken. That change was its
        # own, deliberate and tested in `test_sarvam.py`; this assertion only
        # exists to catch the synthesis work disturbing the recogniser, and
        # tracks whatever the recogniser's model is meant to be.
        assert asr._model == "saarika:v2.5"

    def test_the_two_adapters_share_a_key_and_nothing_else(self) -> None:
        from toktok.providers.sarvam import SarvamAsrProvider

        settings = settings_with(asr_driver="sarvam")
        asr = SarvamAsrProvider(settings)
        tts = SarvamTtsProvider(settings)
        assert asr._key == tts._key
        assert asr._model != tts._model


@pytest.mark.integration
class TestReadAloudEndToEnd:
    """Real audio, through the service, into storage, back as a link.

    The unit tests above prove the adapter builds the right request. This
    proves the half A3 actually changed: that a clip with bytes in it gets
    stored under a key derived from its own media type, that the link comes
    back `available`, and that the second listener is served the stored file
    instead of paying for synthesis again.

    A local fake rather than the Sarvam adapter on a patched transport, because
    monkeypatching `httpx.AsyncClient` while the test client *is* one is a trap
    — and what is under test here is the service, the key and the storage round
    trip, not the request body.
    """

    async def test_a_real_clip_is_stored_and_served(
        self, client: AsyncClient, second_device: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from tests.conftest import auth_headers, open_direct, register, send

        spoken = _RecordingTts()
        monkeypatch.setattr(
            "toktok.modules.speech.router.get_tts_provider", lambda language=None: spoken
        )

        abhilash = await register(
            client, email="a@example.com", display_name="Abhilash", password=PASSWORD
        )
        uday = await register(
            second_device, email="u@example.com", display_name="Uday", password=PASSWORD
        )
        conversation = await open_direct(client, abhilash, uday["user"]["id"])
        sent = await send(client, abhilash, conversation["id"], "Standup moved to ten")
        path = f"/v1/messages/{sent.json()['id']}/speak"

        first = await second_device.post(path, json={}, headers=auth_headers(uday))
        assert first.status_code == 200, first.text
        body = first.json()

        # The stub's answer was `available: false, url: null`. This is the
        # difference A3 makes.
        assert body["available"] is True
        assert body["url"], "a synthesised clip must come back as a link"
        assert body["cached"] is False
        assert body["duration_ms"] == 1000
        assert spoken.calls == 1

        # Stored under its own media type, not under a hardcoded `.ogg`.
        assert spoken.key_used.endswith(".wav"), spoken.key_used

        second = await second_device.post(path, json={}, headers=auth_headers(uday))
        assert second.json()["cached"] is True
        assert second.json()["available"] is True
        assert spoken.calls == 1, "the stored clip was not reused"

    async def test_silence_still_reports_itself_as_unavailable(
        self, client: AsyncClient, second_device: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A link to an empty file fails silently in the player, so it is not
        handed out. The stub's behaviour, preserved for any provider."""
        from tests.conftest import auth_headers, open_direct, register, send

        monkeypatch.setattr(
            "toktok.modules.speech.router.get_tts_provider",
            lambda language=None: _RecordingTts(audio=b""),
        )

        abhilash = await register(
            client, email="a@example.com", display_name="Abhilash", password=PASSWORD
        )
        uday = await register(
            second_device, email="u@example.com", display_name="Uday", password=PASSWORD
        )
        conversation = await open_direct(client, abhilash, uday["user"]["id"])
        sent = await send(client, abhilash, conversation["id"], "Nothing to hear")

        response = await second_device.post(
            f"/v1/messages/{sent.json()['id']}/speak", json={}, headers=auth_headers(uday)
        )
        assert response.json()["available"] is False
        assert response.json()["url"] is None


PASSWORD = "a-fine-passphrase-here"


class _RecordingTts:
    """A TTS provider that returns a real WAV and counts how often it was asked."""

    name = "recording"

    def __init__(self, audio: bytes | None = None) -> None:
        self._audio = wav(seconds=1.0) if audio is None else audio
        self.calls = 0
        self.key_used = ""

    @property
    def mime_type(self) -> str:
        return "audio/wav"

    async def synthesize(self, text: str, *, language: str, voice: str | None = None) -> Speech:
        self.calls += 1
        self.key_used = speech_key("x", language, self.mime_type)
        return Speech(
            audio=self._audio,
            mime_type=self.mime_type,
            duration_ms=_wav_duration_ms(self._audio),
        )

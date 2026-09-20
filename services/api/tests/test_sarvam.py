"""The Sarvam adapter, without Sarvam.

Every test here mocks the transport. The point is to pin the parts that are
ours — which endpoint is called, what comes back, what happens when it does
not — not to check that a vendor's model transcribes well. A suite that calls
the real API would be slow, need a network, and spend the account's credits
on every run.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest

from toktok.config import Settings
from toktok.core.errors import ProviderError
from toktok.providers.registry import get_asr_provider, reset_provider_cache
from toktok.providers.sarvam import SarvamAsrProvider


def settings_with(**overrides: Any) -> Settings:
    base = {
        "sarvam_api_key": "test-key-not-a-real-one",
        "asr_driver": "sarvam",
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


class FakeTransport(httpx.AsyncBaseTransport):
    """Captures the request and replays a canned response."""

    def __init__(self, status: int = 200, payload: dict[str, Any] | None = None, body: str = ""):
        self.status = status
        self.payload = payload
        self.body = body
        self.request: httpx.Request | None = None

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        # Read the body now: the stream is consumed once.
        await request.aread()
        self.request = request
        if self.payload is not None:
            return httpx.Response(self.status, json=self.payload)
        return httpx.Response(self.status, text=self.body)


# Installs a fake transport and hands it back, so a test can assert on the
# request the adapter actually made.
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
    def test_refuses_to_construct_without_a_key(self) -> None:
        """Fail while starting up, naming the setting.

        The alternative is accepting recordings and failing one at a time,
        where the speaker is told "that recording could not be read" and the
        actual cause is a missing environment variable.
        """
        with pytest.raises(ProviderError, match="TOKTOK_SARVAM_API_KEY"):
            SarvamAsrProvider(settings_with(sarvam_api_key=None))

    def test_the_registry_selects_it_for_every_launch_language(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TOKTOK_ASR_DRIVER", "sarvam")
        monkeypatch.setenv("TOKTOK_SARVAM_API_KEY", "test-key-not-a-real-one")
        from toktok.config import get_settings

        get_settings.cache_clear()
        reset_provider_cache()
        try:
            for language in (None, "en-IN", "hi-IN", "te-IN"):
                assert get_asr_provider(language).name == "sarvam"
        finally:
            get_settings.cache_clear()
            reset_provider_cache()


class TestTranscription:
    async def test_calls_the_translate_endpoint_not_plain_transcription(
        self, patched: InstallTransport
    ) -> None:
        """This is the decision the whole English-only guarantee rests on.

        `/speech-to-text` would return the speaker's own words in their own
        script, and every layer above would then be one mistake away from
        showing them. `/speech-to-text-translate` returns English, so the
        regional text is never in the process at all.
        """
        transport = patched(
            FakeTransport(
                payload={"transcript": "Send this to Abhilash.", "language_code": "te-IN"}
            )
        )
        provider = SarvamAsrProvider(settings_with())

        await provider.transcribe(b"audio-bytes", mime_type="audio/wav")

        assert transport.request is not None
        assert transport.request.url.path == "/speech-to-text-translate"

    async def test_returns_english_and_names_the_spoken_language(
        self, patched: InstallTransport
    ) -> None:
        patched(
            FakeTransport(
                payload={
                    "transcript": "Tell Abhilash the login logic needs finishing today.",
                    "language_code": "te-IN",
                    "language_probability": 0.97,
                }
            )
        )
        provider = SarvamAsrProvider(settings_with())

        result = await provider.transcribe(b"audio", mime_type="audio/webm")

        assert result.text == "Tell Abhilash the login logic needs finishing today."
        # The language of the *speech*, not of the text.
        assert result.language == "te-IN"
        assert result.confidence == pytest.approx(0.97)

    async def test_never_carries_the_source_language_words(self, patched: InstallTransport) -> None:
        """There is nothing to leak because nothing was fetched."""
        patched(FakeTransport(payload={"transcript": "Good morning.", "language_code": "hi-IN"}))
        provider = SarvamAsrProvider(settings_with())

        result = await provider.transcribe(b"audio", mime_type="audio/wav")

        assert result.source_text is None

    async def test_sends_the_configured_model(self, patched: InstallTransport) -> None:
        transport = patched(FakeTransport(payload={"transcript": "", "language_code": "en-IN"}))
        provider = SarvamAsrProvider(settings_with(sarvam_stt_model="saaras:v3"))

        await provider.transcribe(b"audio", mime_type="audio/wav")

        assert transport.request is not None
        assert b"saaras:v3" in transport.request.content

    async def test_contact_names_travel_as_a_prompt(self, patched: InstallTransport) -> None:
        """Proper nouns are where a general model fails hardest."""
        transport = patched(FakeTransport(payload={"transcript": "ok", "language_code": "en-IN"}))
        provider = SarvamAsrProvider(settings_with())

        await provider.transcribe(
            b"audio", mime_type="audio/wav", phrase_hints=["Abhilash", "Uday"]
        )

        assert transport.request is not None
        assert b"Abhilash" in transport.request.content
        assert b"Uday" in transport.request.content

    async def test_the_app_language_is_not_asserted_to_the_engine(
        self, patched: InstallTransport
    ) -> None:
        """Someone whose app is English may still say a Telugu sentence.

        Sending the app's language as ground truth would mis-handle exactly
        the code-mixed case this product exists for, so the hint is accepted
        and not forwarded.
        """
        transport = patched(FakeTransport(payload={"transcript": "ok", "language_code": "te-IN"}))
        provider = SarvamAsrProvider(settings_with())

        await provider.transcribe(b"audio", mime_type="audio/wav", language_hint="en-IN")

        assert transport.request is not None
        assert b"language_code" not in transport.request.content

    @pytest.mark.parametrize(
        ("mime", "extension"),
        [
            ("audio/wav", "wav"),
            ("audio/webm", "webm"),
            ("audio/mp4", "mp4"),
            ("audio/ogg", "ogg"),
            ("audio/mpeg", "mp3"),
            # Unknown containers fall back rather than failing the request:
            # the type was already checked against the media rules, and this
            # is the vendor's call to make.
            ("application/octet-stream", "wav"),
        ],
    )
    def test_the_filename_names_the_container(self, mime: str, extension: str) -> None:
        """Sarvam infers the format from the filename, so it must be right."""
        assert SarvamAsrProvider._filename(mime) == f"utterance.{extension}"

    def test_a_codec_parameter_does_not_confuse_the_filename(self) -> None:
        assert SarvamAsrProvider._filename("audio/webm;codecs=opus") == "utterance.webm"

    async def test_an_unrecognised_language_degrades_to_english(
        self, patched: InstallTransport
    ) -> None:
        """A tag we do not speak should produce a readable result, not a 500."""
        patched(FakeTransport(payload={"transcript": "Hello.", "language_code": "kn-IN"}))
        provider = SarvamAsrProvider(settings_with())

        result = await provider.transcribe(b"audio", mime_type="audio/wav")

        assert result.language == "en-IN"
        assert result.text == "Hello."


class TestFailures:
    @pytest.mark.parametrize(
        ("status", "fragment"),
        [
            (401, "credentials"),
            (403, "credentials"),
            (429, "busy"),
            (500, "unavailable"),
            (503, "unavailable"),
            (400, "could not be read"),
        ],
    )
    async def test_each_failure_class_gets_a_sentence_worth_reading(
        self, patched: InstallTransport, status: int, fragment: str
    ) -> None:
        patched(FakeTransport(status=status, body="{}"))
        provider = SarvamAsrProvider(settings_with())

        with pytest.raises(ProviderError) as failure:
            await provider.transcribe(b"audio", mime_type="audio/wav")

        assert fragment in failure.value.message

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
        provider = SarvamAsrProvider(settings_with())

        with pytest.raises(ProviderError, match="Could not reach"):
            await provider.transcribe(b"audio", mime_type="audio/wav")

    async def test_unreadable_json_is_a_provider_error(self, patched: InstallTransport) -> None:
        patched(FakeTransport(status=200, body="<html>gateway</html>"))
        provider = SarvamAsrProvider(settings_with())

        with pytest.raises(ProviderError, match="unreadable"):
            await provider.transcribe(b"audio", mime_type="audio/wav")

    async def test_a_missing_transcript_is_empty_rather_than_an_error(
        self, patched: InstallTransport
    ) -> None:
        """Silence is a legitimate recording, not a failure.

        The interface asks the speaker to try again or type; raising here
        would make "you said nothing" indistinguishable from "the service
        broke".
        """
        patched(FakeTransport(payload={"language_code": "en-IN"}))
        provider = SarvamAsrProvider(settings_with())

        result = await provider.transcribe(b"audio", mime_type="audio/wav")

        assert result.text == ""

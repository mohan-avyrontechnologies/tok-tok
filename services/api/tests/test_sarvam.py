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
    async def test_asks_for_the_words_that_were_spoken(self, patched: InstallTransport) -> None:
        """The decision this file used to pin the other way round.

        `/speech-to-text-translate` answers in English whatever it hears, and
        the old guarantee was that the regional text was never in the process
        at all. The product reversed it: the speaker's own words are the
        record, each reader sees the message in the language they chose, and
        the original is one tap away — so the original is exactly what has to
        be fetched.
        """
        transport = patched(
            FakeTransport(payload={"transcript": "అభిలాష్ కి చెప్పు", "language_code": "te-IN"})
        )
        provider = SarvamAsrProvider(settings_with())

        await provider.transcribe(b"audio-bytes", mime_type="audio/wav")

        assert transport.request is not None
        assert transport.request.url.path == "/speech-to-text"

    async def test_returns_the_spoken_words_and_names_the_language(
        self, patched: InstallTransport
    ) -> None:
        patched(
            FakeTransport(
                payload={
                    "transcript": "రేపు ఉదయం పది గంటలకు మీటింగ్ ఉంది",
                    "language_code": "te-IN",
                    "language_probability": 0.97,
                }
            )
        )
        provider = SarvamAsrProvider(settings_with())

        result = await provider.transcribe(b"audio", mime_type="audio/webm")

        # In the speaker's own script. Nothing here translates.
        assert result.text == "రేపు ఉదయం పది గంటలకు మీటింగ్ ఉంది"
        assert result.language == "te-IN"
        assert result.confidence == pytest.approx(0.97)

    async def test_sends_the_configured_model(self, patched: InstallTransport) -> None:
        transport = patched(FakeTransport(payload={"transcript": "", "language_code": "en-IN"}))
        provider = SarvamAsrProvider(settings_with(sarvam_stt_model="saarika:v2.5"))

        await provider.transcribe(b"audio", mime_type="audio/wav")

        assert transport.request is not None
        assert b"saarika:v2.5" in transport.request.content

    async def test_asks_the_engine_to_work_the_language_out(
        self, patched: InstallTransport
    ) -> None:
        """`unknown` is Saarika's spelling of "identify it yourself".

        Not the same as omitting the field, which the endpoint rejects — so
        this is pinned rather than left to look like an accident.
        """
        transport = patched(FakeTransport(payload={"transcript": "ok", "language_code": "te-IN"}))
        provider = SarvamAsrProvider(settings_with())

        await provider.transcribe(b"audio", mime_type="audio/wav")

        assert transport.request is not None
        assert b"unknown" in transport.request.content

    async def test_does_not_send_contact_names(self, patched: InstallTransport) -> None:
        """They were sent for a year and did nothing.

        The adapter used to pass these as `prompt`, described in the code as
        "the one lever the API offers" over proper nouns. The same audio with
        and without it returns character-identical transcripts, on both
        endpoints — "రుగ్వైలాభ్" comes back "రుగ్వేలాబ్" either way. So they
        are accepted and dropped, and the work of getting a name from speech
        to a contact row happens in the extraction model's transliteration
        and `core.resolver`, where it can be measured.
        """
        transport = patched(FakeTransport(payload={"transcript": "ok", "language_code": "en-IN"}))
        provider = SarvamAsrProvider(settings_with())

        await provider.transcribe(
            b"audio", mime_type="audio/wav", phrase_hints=["Abhilash", "Uday"]
        )

        assert transport.request is not None
        assert b"Abhilash" not in transport.request.content
        assert b"prompt" not in transport.request.content

    async def test_the_app_language_is_not_asserted_to_the_engine(
        self, patched: InstallTransport
    ) -> None:
        """Someone whose app is English may still say a Telugu sentence.

        Sending the app's language as ground truth would mis-handle exactly
        the code-mixed case this product exists for — and now that the
        transcript is translated *from* the detected language for every other
        reader, getting it wrong mistranslates the message rather than merely
        mislabelling it. So the hint is accepted and not forwarded.
        """
        transport = patched(FakeTransport(payload={"transcript": "ok", "language_code": "te-IN"}))
        provider = SarvamAsrProvider(settings_with())

        await provider.transcribe(b"audio", mime_type="audio/wav", language_hint="en-IN")

        assert transport.request is not None
        assert b"en-IN" not in transport.request.content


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

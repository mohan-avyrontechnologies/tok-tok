"""Deterministic stub adapters.

Every provider defaults to one of these so the whole stack boots, the tests
run, and P1–P4 proceed with no vendor keys at all. They are honest about
being stubs: nothing here pretends to be a real transcription.
"""

from __future__ import annotations

from typing import Any, ClassVar, Literal

from toktok.core.errors import ProviderError
from toktok.core.named_places import Candidate
from toktok.logging import get_logger
from toktok.providers.interfaces import (
    GroundedAnswer,
    PresignedUpload,
    PushResult,
    Speech,
    StoredObject,
    StructuredResult,
    Transcript,
    Translation,
    Word,
)

log = get_logger(__name__)


class StubAsrProvider:
    name = "stub"

    async def transcribe(
        self,
        audio: bytes,
        *,
        mime_type: str,
        language_hint: str | None = None,
        phrase_hints: list[str] | None = None,
    ) -> Transcript:
        # Length-derived so tests get a stable, non-random value.
        duration_ms = max(1000, len(audio) // 16)
        return Transcript(
            text="[stub transcript — configure TOKTOK_ASR_DRIVER for real speech]",
            language=language_hint or "en-IN",
            confidence=0.0,
            duration_ms=duration_ms,
            words=[Word(text="stub", start_ms=0, end_ms=duration_ms)],
        )


class StubLlmProvider:
    name = "stub"

    async def extract(
        self,
        *,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        max_tokens: int = 1024,
    ) -> StructuredResult:
        return StructuredResult(data={}, model="stub", input_tokens=0, output_tokens=0)

    async def search_answer(
        self,
        *,
        system: str,
        prompt: str,
        max_tokens: int = 1024,
    ) -> GroundedAnswer:
        """Refuses, where the other stubs return something harmless.

        Every other method here hands back empty output on purpose: an empty
        extraction or a zero vector is obviously nothing, and the stack runs
        keyless. This one is asked what a car costs today, and the only
        plausible-looking stub answer is a made-up price with a made-up
        source under it — which is indistinguishable from a real one and is
        the exact failure grounding exists to prevent.

        So it says it cannot. The caller already handles a failed grounded
        lookup by declining to answer rather than falling back to memory,
        which is the behaviour worth exercising locally anyway.
        """
        raise ProviderError(
            "Live lookups need a real model. Set TOKTOK_LLM_DRIVER=google with a key."
        )

    async def embed(
        self,
        texts: list[str],
        *,
        task: Literal["document", "query"] = "document",
    ) -> list[list[float]]:
        from toktok.db.models import EMBEDDING_DIM

        return [[0.0] * EMBEDDING_DIM for _ in texts]

    async def read_file(
        self,
        data: bytes,
        *,
        mime_type: str,
        instruction: str,
        max_tokens: int = 1024,
    ) -> str:
        """Say plainly that nothing looked at it.

        Not a plausible description, and not an empty string. A stub that
        invented "a screenshot of a login form" would be indistinguishable
        from a real reading, and a developer would only find out when the
        answers about the picture turned out to be fiction. Indexed, this
        marker is obvious in any search result that surfaces it.
        """
        return "[no vision model configured, so this data was not read]"

    async def read_audio(
        self,
        audio: bytes,
        *,
        mime_type: str,
        instruction: str,
        max_tokens: int = 8192,
    ) -> str:
        """Say plainly that nothing listened to it.

        Not a plausible transcript. An invented one would be summarised,
        have action items drawn out of it, and be read by somebody who was
        not at the meeting — and nothing downstream could tell.
        """
        return "[no speech model configured, so this recording was not transcribed]"


class StubTranslationProvider:
    """Marks the text rather than pretending to translate it.

    Returning the original silently would make an untranslated message look
    translated, and the reader would never know they were reading something
    the system could not handle. The marker is ugly on purpose.
    """

    name = "stub"

    async def translate(
        self, text: str, *, target_language: str, source_language: str | None = None
    ) -> Translation:
        from toktok.core.languages import normalise, same_language

        target = normalise(target_language)
        source = normalise(source_language)

        if same_language(source, target):
            return Translation(
                text=text,
                source_language=source,
                target_language=target,
                provider=self.name,
            )

        return Translation(
            text=f"[{target} translation unavailable] {text}",
            source_language=source,
            target_language=target,
            provider=self.name,
        )


class StubTtsProvider:
    name = "stub"

    @property
    def mime_type(self) -> str:
        return "audio/ogg"

    async def synthesize(
        self,
        text: str,
        *,
        language: str,
        voice: str | None = None,
        pace: float | None = None,
    ) -> Speech:
        return Speech(audio=b"", mime_type=self.mime_type, duration_ms=0)


class StubPushProvider:
    name = "stub"

    async def send(
        self,
        *,
        tokens: list[str],
        title: str,
        body: str,
        data: dict[str, str] | None = None,
        channel: str | None = None,
        tag: str | None = None,
        sticky: bool = False,
        data_only: bool = False,
        ttl_seconds: int | None = None,
    ) -> PushResult:
        return PushResult(delivered=list(tokens), invalid_tokens=[])


class StubStorageProvider:
    """In-memory storage, for unit tests that must not touch MinIO."""

    name = "stub"

    def __init__(self) -> None:
        self._objects: dict[str, bytes] = {}
        self._types: dict[str, str] = {}

    async def presign_upload(
        self, *, storage_key: str, mime_type: str, max_bytes: int
    ) -> PresignedUpload:
        return PresignedUpload(
            url="memory://upload", fields={}, storage_key=storage_key, expires_in=900
        )

    async def presign_download(self, *, storage_key: str) -> str:
        return f"memory://{storage_key}"

    async def get_object(self, *, storage_key: str) -> bytes:
        return self._objects[storage_key]

    async def put_object(self, *, storage_key: str, data: bytes, mime_type: str) -> None:
        self._objects[storage_key] = data
        self._types[storage_key] = mime_type

    async def head_object(self, *, storage_key: str) -> StoredObject | None:
        if storage_key not in self._objects:
            return None
        return StoredObject(
            storage_key=storage_key,
            size_bytes=len(self._objects[storage_key]),
            mime_type=self._types.get(storage_key, "application/octet-stream"),
        )

    async def delete_object(self, *, storage_key: str) -> None:
        self._objects.pop(storage_key, None)
        self._types.pop(storage_key, None)


class StubMailProvider:
    """Logs the message instead of sending it.

    The only stub in this file that is genuinely useful in development rather
    than merely harmless: a reset link printed in the API log is exactly what
    somebody testing the flow on their own machine needs, and it beats making
    them read a Mailpit inbox for a feature that is two screens long.

    The link is in `text`, so logging the body is logging the credential. That
    is the right trade for a driver whose whole purpose is local development —
    and it is why this must never be the configured driver anywhere a real
    person has an account. Production selects `smtp`.
    """

    name = "stub"

    async def send(self, *, to: str, subject: str, text: str, html: str | None = None) -> None:
        log.info("mail.not_sent", to=to, subject=subject, body=text)


class StubGeocoder:
    """A geocoder for tests and for a laptop with no network.

    Answers three names and nothing else, and the three are chosen to make
    the interesting cases reachable: one that is genuinely ambiguous, one
    that is not, and one whose only answer is too broad to put a fence
    around. A stub that always returned a single usable result would let a
    one-candidate shortcut pass every test.
    """

    name = "stub"
    #: Fixed. The stub's answers are a table in this file, so they change
    #: when the file changes and a version would be one more thing to
    #: remember. See `GeocodingProvider.strategy` for what this is for.
    strategy = "1"

    #: Keyed on the case-folded name, which is how a caller has it after
    #: `named_places.said_key`.
    ANSWERS: ClassVar[dict[str, list[Candidate]]] = {
        "manikonda": [
            Candidate("Manikonda, Rangareddy, Telangana", 17.3927, 78.3875, kind="suburb"),
            Candidate("Manikonda, Mahbubnagar, Telangana", 16.7310, 78.0030, kind="village"),
        ],
        "gachibowli": [
            Candidate("Gachibowli, Hyderabad, Telangana", 17.4401, 78.3489, kind="suburb"),
        ],
        "telangana": [
            Candidate("Telangana, India", 17.8495, 79.1151, kind="state"),
        ],
    }

    async def geocode(
        self,
        query: str,
        *,
        near: tuple[float, float] | None = None,
        country: str | None = "in",
        limit: int = 5,
    ) -> list[Candidate]:
        return list(self.ANSWERS.get((query or "").strip().casefold(), []))[:limit]

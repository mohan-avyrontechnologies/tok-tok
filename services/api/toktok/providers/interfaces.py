"""Provider contracts.

Every external capability is a ``Protocol`` with one adapter per vendor, so
switching an ASR engine per language is a registry lookup rather than a
refactor. Nothing outside ``providers/`` imports a vendor SDK.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

from toktok.core.named_places import Candidate


# ---------------------------------------------------------------------------
# Speech to text
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class Word:
    text: str
    start_ms: int
    end_ms: int


@dataclass(frozen=True, slots=True)
class Transcript:
    """What was said, in the language it was said in.

    ``text`` is **the speaker's own words**, in their own script. That is a
    deliberate reversal: it used to be the English rendering, on the
    reasoning that everything downstream wanted English and making the
    obvious field the English one meant regional text could not leak by
    accident.

    The product decided the other way. The original is the record, and each
    reader is shown the message in the language they chose — translated from
    what was actually said rather than from an English paraphrase of it, with
    the original one tap away. A pivot through English is a second lossy step
    nobody asked for, and it threw away the only copy of the sentence
    somebody actually spoke.

    ``source_text`` therefore had nothing left to hold and is gone. It
    existed for a "show me what I actually said" affordance that ``text`` now
    *is*.

    ``language`` is the language that was spoken, reported by the recogniser
    rather than taken from the speaker's app setting — somebody reading
    Tok-Tok in English may still say a sentence in Telugu, and that sentence
    is what has to be translated for everyone else.
    """

    text: str
    language: str
    confidence: float
    duration_ms: int
    words: list[Word] = field(default_factory=list)


@runtime_checkable
class AsrProvider(Protocol):
    name: str

    async def transcribe(
        self,
        audio: bytes,
        *,
        mime_type: str,
        language_hint: str | None = None,
        # Contact names, offered to a recogniser that can bias toward them.
        # Kept in the protocol because it is the right shape for an engine
        # that supports it — but measured and found to be ignored by Sarvam,
        # which is the only one in use. Proper names reach a contact row via
        # the extraction model's transliteration and `core.resolver`
        # instead; see the Sarvam adapter's docstring for the two
        # transcripts that settle it.
        phrase_hints: list[str] | None = None,
    ) -> Transcript: ...


# ---------------------------------------------------------------------------
# Language understanding
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class StructuredResult:
    data: dict[str, Any]
    model: str
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True, slots=True)
class Citation:
    """Where a grounded claim came from."""

    title: str
    uri: str


@dataclass(frozen=True, slots=True)
class GroundedAnswer:
    """An answer the model looked up rather than remembered.

    Prose, not a structure, and that is forced rather than chosen: Gemini
    will not combine the Google Search tool with constrained JSON decoding.
    A request carrying both a `response_schema` and `google_search` is
    refused, so the grounded path gives up the shape that every other call
    here relies on. It is the right trade for the one job it has — a price
    is a sentence with a date and a source in it, not a field.

    `citations` being empty is the case worth handling rather than ignoring.
    It means the model answered without the search returning anything, which
    makes the answer a remembered one wearing the clothes of a looked-up
    one — exactly what grounding exists to prevent. The caller treats an
    uncited grounded answer as a failure.
    """

    text: str
    citations: list[Citation]
    #: The queries the model actually ran. Shown to nobody; logged, because
    #: a wrong answer is usually a wrong search and there is otherwise no
    #: way to see which was which.
    queries: list[str]
    model: str
    input_tokens: int
    output_tokens: int


@runtime_checkable
class LlmProvider(Protocol):
    name: str

    async def extract(
        self,
        *,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        max_tokens: int = 1024,
    ) -> StructuredResult:
        """Return output validated against ``schema``.

        Implementations must use the vendor's tool/structured-output mode.
        Parsing prose is not an acceptable fallback — a malformed result is
        an error, not something to salvage.
        """
        ...

    async def search_answer(
        self,
        *,
        system: str,
        prompt: str,
        max_tokens: int = 1024,
    ) -> GroundedAnswer:
        """Answer using a live web search, with the sources that were used.

        For the questions whose answer changes without anybody editing a
        document: what a car costs today, whether a model is still sold,
        which variants exist this year. A model answering those from its
        weights states last year's price in the present tense, and is most
        confident exactly where it is most stale.

        Deliberately separate from `extract` rather than a flag on it. The
        two cannot be combined — a vendor that grounds on search will not
        also constrain the output to a schema — so a caller has to choose,
        and a parameter that silently changed the return shape would hide
        that. The cost differs too: this is the expensive path, and it
        should be visible at the call site which one is being taken.

        A provider with no search capability should raise `ProviderError`
        rather than quietly answering from memory, which would defeat the
        only reason to call this.
        """
        ...

    async def embed(
        self,
        texts: list[str],
        *,
        # What these vectors are *for*. Not a vendor detail leaking through:
        # retrieval embeddings are asymmetric, and a question and the passage
        # that answers it are deliberately embedded into different regions of
        # the space. Embedding a query as though it were a document is a
        # quiet, unmeasurable loss of recall — every search still returns
        # results, they are just slightly the wrong ones.
        #
        # Defaults to "document" because indexing is the bulk of the calls.
        # A provider with one symmetric model ignores it.
        task: Literal["document", "query"] = "document",
    ) -> list[list[float]]: ...

    async def read_file(
        self,
        data: bytes,
        *,
        mime_type: str,
        # What to do with it. A description for the documents pipeline, a
        # question when somebody is asking about a screenshot in a chat.
        # One method rather than `describe` and `ask` and `ocr`, because to
        # a vision model those are the same call with different words, and
        # three methods would be three things to keep in step.
        instruction: str,
        max_tokens: int = 1024,
    ) -> str:
        """Read a file the model can look at, and answer in prose.

        Called `read_file` rather than `read_image` because a PDF goes through
        here too. A scan — pages that are pictures of words — extracts to
        nothing with a parser, and the only thing that can read it is a model
        that can see; the mime type is passed through, so the same call serves
        both. The alternative was rasterising pages, which needs a native
        library and produces worse results than handing over the PDF.

        Returns text, deliberately, rather than a structure. What comes back
        is fed to the same chunker and the same embeddings as a PDF's text,
        which is what lets an image be asked questions in exactly the way a
        document is — with the same retrieval, the same citations and the
        same ability to say it does not know.

        Implementations that cannot see raise, as ``embed`` does. An empty
        string would index a picture as though it contained nothing, which
        is indistinguishable from a blank page and unrecoverable later.
        """
        ...

    async def read_audio(
        self,
        audio: bytes,
        *,
        mime_type: str,
        instruction: str,
        max_tokens: int = 8192,
    ) -> str:
        """Transcribe a recording, with the speakers told apart.

        Prose rather than a structure, like ``read_file``: a transcript is
        text, and everything built on top of it — the summary, the points,
        the things people agreed to do — is a second ``extract`` call over
        that text with a schema. Two calls of shapes this provider already
        has, rather than one bespoke audio pipeline.

        ``max_tokens`` is large by default because the answer is the whole
        conversation. An hour of speech is roughly nine thousand words.
        """
        ...


# ---------------------------------------------------------------------------
# Translation
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class Translation:
    text: str
    # What the source turned out to be. A caller may not know: a message
    # typed in Telugu is not tagged, it is just text.
    source_language: str
    target_language: str
    provider: str


@runtime_checkable
class TranslationProvider(Protocol):
    name: str

    async def translate(
        self, text: str, *, target_language: str, source_language: str | None = None
    ) -> Translation:
        """Render text in another language.

        Implementations must return the original text unchanged when source
        and target are the same language — translating English into English
        is a round trip that costs money and can only make the text worse.
        """
        ...


# ---------------------------------------------------------------------------
# Speech synthesis
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class Speech:
    audio: bytes
    mime_type: str
    duration_ms: int


@runtime_checkable
class TtsProvider(Protocol):
    name: str

    @property
    def mime_type(self) -> str:
        """What this provider's audio will be, before any is made.

        Declared on the Protocol rather than read off the `Speech` afterwards
        because the caller needs it *first*: synthesised clips are cached in
        object storage under a deterministic key, the key carries the format's
        extension, and looking for a cached clip therefore means knowing the
        format before there is a clip to ask.
        """
        ...

    async def synthesize(
        self,
        text: str,
        *,
        language: str,
        voice: str | None = None,
        pace: float | None = None,
    ) -> Speech: ...


# ---------------------------------------------------------------------------
# Object storage
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class StoredObject:
    """What storage says about an object.

    The server reads size and content type from here rather than believing
    the client, because a client that uploaded a 40 MB executable can still
    claim it sent a 2 KB PNG.
    """

    storage_key: str
    size_bytes: int
    mime_type: str


@dataclass(frozen=True, slots=True)
class PresignedUpload:
    url: str
    fields: dict[str, str]
    storage_key: str
    expires_in: int


@runtime_checkable
class GeocodingProvider(Protocol):
    """A name to somewhere on the map.

    Returns *candidates* rather than an answer, which is the whole shape of
    the feature: for Indian locality names a free geocoder offers several
    plausible results almost every time, and the product asks once and
    remembers rather than guessing well. A protocol that returned a single
    coordinate would have made that impossible to build on.

    An empty list is a real answer — most of what people say is not a place.
    Raising is reserved for the service having failed, so a caller can tell
    "there is no such place" from "ask again later".
    """

    name: str

    #: How this provider searches, as a short token.
    #:
    #: Part of the cache key alongside `name`, and that is the whole reason
    #: it exists. A geocode is cached for thirty days, so *changing how the
    #: search works does not change any answer anybody already has* — the
    #: fix ships and every name looked up before it keeps returning the old
    #: result until the entry ages out.
    #:
    #: Found the hard way: "aminpur" near Hyderabad had been cached by the
    #: single-pass search that answered with a village 137 km away, and the
    #: two-pass replacement would not have been consulted for a month.
    #:
    #: Bump it whenever the questions asked of the service change. The name
    #: alone is the provider's identity; this is its method.
    strategy: str

    async def geocode(
        self,
        query: str,
        *,
        near: tuple[float, float] | None = None,
        country: str | None = "in",
        limit: int = 5,
    ) -> list[Candidate]: ...


@runtime_checkable
class StorageProvider(Protocol):
    name: str

    async def presign_upload(
        self, *, storage_key: str, mime_type: str, max_bytes: int
    ) -> PresignedUpload: ...

    async def presign_download(self, *, storage_key: str) -> str: ...

    async def head_object(self, *, storage_key: str) -> StoredObject | None:
        """Metadata for an uploaded object, or None if it is not there."""
        ...

    async def get_object(self, *, storage_key: str) -> bytes: ...

    async def put_object(self, *, storage_key: str, data: bytes, mime_type: str) -> None: ...

    async def delete_object(self, *, storage_key: str) -> None: ...


# ---------------------------------------------------------------------------
# Push notifications
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class PushResult:
    delivered: list[str]
    # Tokens the provider rejected as permanently invalid — these get pruned
    # from the devices table rather than retried.
    invalid_tokens: list[str]


@runtime_checkable
class PushProvider(Protocol):
    name: str

    async def send(
        self,
        *,
        tokens: list[str],
        title: str,
        body: str,
        data: dict[str, str] | None = None,
        # Which Android channel draws it. Not a vendor detail leaking through:
        # since Android 8 the channel — not the payload — decides whether a
        # notification makes a sound or appears over what is on screen, so a
        # caller that cannot name one cannot ask to be heard.
        channel: str | None = None,
        # Whether it stays in the shade until it is acted on, rather than
        # being swipeable away. For a reminder, which is a thing somebody
        # asked to be interrupted by: a swipe is easy to do half-asleep and
        # indistinguishable afterwards from never having been reminded.
        sticky: bool = False,
        # An identity for the notification. Two sharing a tag replace each
        # other rather than stacking, which is what keeps a reminder to one
        # entry when the device also scheduled it locally.
        tag: str | None = None,
        # Whether to send `data` alone, with no notification payload at all.
        #
        # Not a tidying option — it changes *which code runs on the phone*.
        # Firebase hands a message carrying a notification payload to the
        # system tray when the app is backgrounded or killed, and the app's
        # own messaging service is never called. A data-only message is
        # always delivered to that service instead, at any app state, and
        # draws nothing by itself.
        #
        # So this is for the one case that needs native code to run on a
        # phone with no app alive: reading an announcement out loud. Default
        # false, because an app that has been killed cannot draw a
        # notification and data-only is therefore the wrong choice for
        # anything meant to be seen.
        data_only: bool = False,
        # How long Firebase should keep trying, in seconds. `None` leaves
        # its default of four weeks.
        #
        # Worth setting for anything whose meaning expires. A deferred
        # announcement that arrives four minutes late would have the phone
        # read out a message the person has already read, which is worse than
        # not reading it at all.
        ttl_seconds: int | None = None,
    ) -> PushResult: ...


# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------
@runtime_checkable
class MailProvider(Protocol):
    """Sending one message to one person.

    Deliberately the narrowest surface that covers what this product does with
    email, which is exactly one thing: hand somebody a link they asked for
    because they cannot sign in. No templates, no attachments, no bulk — those
    are a marketing tool's problems and adding them here would invite the
    product to grow a mailing list.

    Both a plain-text and an HTML body, because a reset link has to survive a
    client that renders neither well. The text part is not a fallback nobody
    reads; it is what a terminal mail client and most spam filters see.
    """

    name: str

    async def send(
        self,
        *,
        to: str,
        subject: str,
        text: str,
        html: str | None = None,
    ) -> None:
        """Deliver it, or raise.

        Raising is the contract. A caller that needs to know whether a reset
        link went out cannot be handed a silent failure — though note that
        `request_reset` deliberately does not tell the *user* either way, for
        reasons that have nothing to do with this interface.
        """
        ...

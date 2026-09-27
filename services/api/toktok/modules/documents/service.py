"""Reading a document, and answering from it.

Four steps, and the last one is the only one with a model in it: extract the
text, cut it into chunks, embed each chunk, and — when a question arrives —
find the chunks that look like they answer it and ask the model to write an
answer *from those chunks only*.

That last constraint is the whole design. A model asked "what is the notice
period?" with no context will answer, fluently, from nothing. Asked the same
question with three paragraphs of the actual contract and told to use only
those, it either answers from the contract or says the contract does not say.
The difference is not the model's honesty, it is whether the honest answer was
made available to it — so the retrieved chunks are the entire context, and the
schema has a `found` field so "it is not in here" is a first-class answer
rather than a sentence the model has to be trusted to produce.

Citations exist for the same reason. An answer with a quote can be checked
against the page in a second; an answer without one has to be believed.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from typing import Any

import pypdf
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.core.errors import NotFoundError, ValidationError
from toktok.core.ids import new_id
from toktok.db.models import Document, DocumentChunk
from toktok.logging import get_logger
from toktok.providers.interfaces import LlmProvider

log = get_logger(__name__)

# Roughly a long paragraph. Small enough that a retrieved chunk is mostly
# relevant text rather than a page of surrounding noise, large enough that a
# sentence keeps the context that gives it meaning — a clause that says "it
# shall be thirty days" needs whatever "it" was.
# Room for a thorough description of a dense screenshot — a settings page
# with thirty labels transcribed runs long, and a description truncated
# mid-sentence indexes as a document that trails off.
IMAGE_DESCRIPTION_TOKENS = 2048

CHUNK_CHARS = 1200
# Carried from the end of one chunk into the start of the next, so a sentence
# that straddles a boundary is whole in at least one of them. Without it, the
# answer to a question is occasionally cut in half and neither half retrieves.
CHUNK_OVERLAP = 150

# How many chunks an answer is allowed to see. More is not better: the point
# is to give the model the relevant passages, and padding them with the
# next-best ones invites an answer assembled from the wrong paragraph.
TOP_K = 6

# A cap on the file, not on ambition. Beyond this the request is holding
# several megabytes in memory while it extracts, and the person is watching a
# spinner either way.
MAX_BYTES = 20 * 1024 * 1024
MAX_PAGES = 400

SUMMARY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {
            "type": "string",
            "description": (
                "Two or three sentences saying what this document is and what it covers."
            ),
        },
    },
    "required": ["summary"],
}

ANSWER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "found": {
            "type": "boolean",
            "description": "True only if the passages actually answer the question.",
        },
        "answer": {
            "type": "string",
            "description": "The answer, from the passages alone. Empty when found is false.",
        },
        "quotes": {
            "type": "array",
            "description": "Short verbatim quotes from the passages supporting the answer.",
            "items": {"type": "string"},
        },
    },
    "required": ["found", "answer", "quotes"],
}

_SUMMARY_SYSTEM = (
    "You summarise documents. Say what the document is and what it covers, in "
    "two or three plain sentences. Do not editorialise and do not speculate "
    "about anything the text does not contain."
)

_ANSWER_SYSTEM = (
    "You answer questions using only the passages you are given.\n\n"
    "If the passages answer the question, set found to true, answer from them, "
    "and quote the words you relied on.\n\n"
    "If they do not, set found to false and leave answer empty. Do not answer "
    "from general knowledge, do not infer beyond what is written, and do not "
    "apologise — a document that does not cover something is an ordinary "
    "outcome, not a failure."
)


@dataclass(frozen=True, slots=True)
class Answer:
    """What came back, and what it was based on."""

    found: bool
    answer: str
    quotes: list[str]
    # The chunks that were retrieved, whether or not the model used them.
    # Returned so a person can see what was searched and judge for
    # themselves — the retrieval is as capable of being wrong as the model.
    passages: list[dict[str, Any]]


# What a vision model can read. Kept beside `extract_text` rather than inside
# it, because images take a different route entirely: `extract_text` is pure
# and synchronous, and reading a picture is a network call to a model.
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp")

_IMAGE_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}

# What the model is asked to produce. Description *and* transcription in one
# pass, because the text becomes the only record of the picture: it is what
# gets chunked, embedded and searched, and anything left out of it can never
# be asked about afterwards.
#
# Written to be read back as prose rather than as a form. The chunker splits
# on paragraphs, and a bulleted list of attributes chunks into fragments that
# retrieve badly.
_READ_IMAGE = (
    "Describe this image in detail, as plain prose. Include every piece of "
    "text you can read in it, transcribed exactly, including labels, buttons, "
    "headings, error messages and handwriting. Describe the layout, the "
    "people or objects, and anything that would matter to somebody who "
    "cannot see it. If it is a screenshot, say what application or page it "
    "appears to be and what state it is in. Do not speculate beyond what is "
    "visible."
)


def is_image(filename: str) -> bool:
    return filename.lower().endswith(IMAGE_SUFFIXES)


def image_mime(filename: str) -> str:
    """The type to hand the vision model, from the name we were given."""
    suffix = filename.lower().rsplit(".", 1)[-1]
    return _IMAGE_MIME.get(f".{suffix}", "image/png")


def extract_text(filename: str, data: bytes) -> tuple[str, int | None]:
    """The document's words, and how many pages they came from.

    PDFs and plain text only. A scanned PDF — pages that are images of words
    rather than words — extracts to nothing, and that is reported as an empty
    document rather than an error, because the file is fine and the problem is
    that it needs OCR this does not do yet.
    """
    lowered = filename.lower()

    if lowered.endswith(".pdf"):
        try:
            reader = pypdf.PdfReader(io.BytesIO(data))
        except Exception as exc:
            raise ValidationError("That PDF could not be opened.") from exc

        if reader.is_encrypted:
            # Not something to attempt with a guessed empty password: a file
            # locked on purpose should stay locked.
            raise ValidationError("That PDF is password protected.")

        pages = len(reader.pages)
        if pages > MAX_PAGES:
            raise ValidationError(f"That document is {pages} pages. The limit is {MAX_PAGES}.")

        parts: list[str] = []
        for page in reader.pages:
            try:
                parts.append(page.extract_text() or "")
            except Exception:
                # One unreadable page should not lose the other three hundred.
                parts.append("")
        return "\n\n".join(parts), pages

    if lowered.endswith((".txt", ".md", ".markdown")):
        try:
            return data.decode("utf-8"), None
        except UnicodeDecodeError as exc:
            raise ValidationError("That file is not readable as text.") from exc

    if is_image(lowered):
        # Reached only if something bypassed `DocumentService.ingest`, which
        # routes images to the vision model before it gets here. Named
        # explicitly so the message is about the route rather than the file.
        raise ValidationError("Images are read by the vision model, not by extract_text().")

    raise ValidationError("Only PDF, text, Markdown and image files can be read.")


def chunk(text: str) -> list[str]:
    """Cut the text into overlapping pieces, preferring paragraph breaks.

    Split on blank lines first, because a paragraph is a unit somebody wrote
    on purpose and cutting mid-thought loses what the thought was. Paragraphs
    longer than a chunk are then cut by length — a badly formatted document is
    still worth reading.
    """
    cleaned = re.sub(r"[ \t]+", " ", text).strip()
    if not cleaned:
        return []

    chunks: list[str] = []
    current = ""

    for paragraph in re.split(r"\n\s*\n", cleaned):
        paragraph = paragraph.strip()
        if not paragraph:
            continue

        while len(paragraph) > CHUNK_CHARS:
            # A single paragraph longer than a whole chunk: take a chunk's
            # worth and keep going from just behind the cut.
            if current:
                chunks.append(current.strip())
                current = ""
            chunks.append(paragraph[:CHUNK_CHARS].strip())
            paragraph = paragraph[CHUNK_CHARS - CHUNK_OVERLAP :]

        if len(current) + len(paragraph) + 2 > CHUNK_CHARS:
            chunks.append(current.strip())
            # Start the next chunk with the tail of this one, so a sentence
            # spanning the boundary survives whole somewhere.
            current = current[-CHUNK_OVERLAP:] if current else ""

        current = f"{current}\n\n{paragraph}".strip() if current else paragraph

    if current.strip():
        chunks.append(current.strip())
    return [c for c in chunks if c]


class DocumentService:
    def __init__(self, db: AsyncSession, llm: LlmProvider) -> None:
        self.db = db
        self.llm = llm

    async def ingest(self, *, owner_id: str, filename: str, data: bytes) -> Document:
        """Read the file, remember it, and index it for questions.

        Done inline rather than queued. A person who has just uploaded a
        contract is waiting to ask about it, and a job that returns them to a
        list with a spinner on it is a worse answer than fifteen seconds of
        honest work. The cost is a slow request; the cap on file size is what
        bounds it.
        """
        if not data:
            raise ValidationError("That file is empty.")
        if len(data) > MAX_BYTES:
            raise ValidationError(f"That file is larger than {MAX_BYTES // (1024 * 1024)} MB.")

        if is_image(filename):
            # An image is a document whose text was read by a vision model
            # instead of a PDF parser. Everything downstream — chunking,
            # embedding, retrieval, the citations, the ability to answer
            # "this does not say" — is the same machinery, because by this
            # line the picture has become prose like any other document.
            text = await self.llm.read_image(
                data,
                mime_type=image_mime(filename),
                instruction=_READ_IMAGE,
                max_tokens=IMAGE_DESCRIPTION_TOKENS,
            )
            pages = None
        else:
            text, pages = extract_text(filename, data)
        pieces = chunk(text)

        document = Document(
            id=new_id(),
            owner_id=owner_id,
            attachment_id=None,
            filename=filename[:255],
            page_count=pages,
            extracted_text=text or None,
            status="processing",
        )
        self.db.add(document)
        await self.db.flush()

        if not pieces:
            # A scanned PDF, or a file with no words in it. Stored rather than
            # rejected: the person can see it arrived and see why it is not
            # answerable, which beats an upload that silently did nothing.
            document.status = "failed"
            document.error = "No text could be read from this file. It may be a scan."
            return document

        try:
            vectors = await self.llm.embed(pieces, task="document")
        except Exception as exc:
            document.status = "failed"
            document.error = "The document could not be indexed."
            log.warning("documents.embed_failed", error=type(exc).__name__)
            return document

        for ordinal, (content, embedding) in enumerate(zip(pieces, vectors, strict=True)):
            self.db.add(
                DocumentChunk(
                    id=new_id(),
                    document_id=document.id,
                    ordinal=ordinal,
                    content=content,
                    embedding=embedding,
                )
            )

        # Flushed here, not left to the commit at the end of the request. The
        # session runs with `autoflush=False`, so anything counting these rows
        # before then sees none of them — which is how an upload that had just
        # indexed a document reported "0 passages indexed" back to the phone.
        await self.db.flush()

        document.summary = await self._summarise(pieces)
        document.status = "ready"
        log.info("documents.ingested", document_id=document.id, chunks=len(pieces), pages=pages)
        return document

    async def _summarise(self, pieces: list[str]) -> str | None:
        """Two or three sentences, from the front of the document.

        The opening chunks rather than the whole text: a title page, an
        abstract or a first clause say what a document *is* far more reliably
        than an average over three hundred pages, and this costs one short
        call instead of a long one.
        """
        opening = "\n\n".join(pieces[:4])[: CHUNK_CHARS * 4]
        try:
            result = await self.llm.extract(
                system=_SUMMARY_SYSTEM,
                prompt=opening,
                schema=SUMMARY_SCHEMA,
                max_tokens=400,
            )
        except Exception as exc:
            # A document without a summary is still fully answerable. Losing
            # the upload over a subtitle would be the wrong trade.
            log.info("documents.summary_skipped", error=type(exc).__name__)
            return None
        summary = str(result.data.get("summary") or "").strip()
        return summary or None

    async def ask(self, *, owner_id: str, document_id: str, question: str) -> Answer:
        """Answer from this document, or say that it does not say."""
        question = question.strip()
        if not question:
            raise ValidationError("Ask a question first.")

        document = await self.get(owner_id=owner_id, document_id=document_id)
        if document.status != "ready":
            raise ValidationError("That document is not ready to answer questions yet.")

        # The question is embedded as a *query*, not as a document. The two
        # are deliberately different regions of the space — see the `task`
        # parameter on LlmProvider.embed.
        query_vector = (await self.llm.embed([question], task="query"))[0]

        rows = (
            await self.db.execute(
                select(
                    DocumentChunk.ordinal,
                    DocumentChunk.page,
                    DocumentChunk.content,
                    DocumentChunk.embedding.cosine_distance(query_vector).label("distance"),
                )
                .where(DocumentChunk.document_id == document.id)
                .order_by("distance")
                .limit(TOP_K)
            )
        ).all()

        passages = [
            {"ordinal": row.ordinal, "page": row.page, "content": row.content} for row in rows
        ]
        if not passages:
            return Answer(found=False, answer="", quotes=[], passages=[])

        # Numbered, so a quote can be traced back to the passage it came from
        # rather than to the document in general.
        numbered = "\n\n".join(f"[Passage {row.ordinal}]\n{row.content}" for row in rows)
        prompt = f"Passages from “{document.filename}”:\n\n{numbered}\n\nQuestion: {question}"
        try:
            result = await self.llm.extract(
                system=_ANSWER_SYSTEM,
                prompt=prompt,
                schema=ANSWER_SCHEMA,
                max_tokens=900,
            )
        except Exception:
            # Re-raised as-is by the caller's error handling; the provider
            # already produced a sentence a person can act on.
            raise

        found = bool(result.data.get("found"))
        answer = str(result.data.get("answer") or "").strip()
        quotes = [str(q) for q in (result.data.get("quotes") or []) if str(q).strip()]

        # A "found" with nothing in it is not an answer. Treated as not found,
        # because an empty confident answer is the worst of both.
        if found and not answer:
            found = False

        log.info("documents.answered", document_id=document.id, found=found, passages=len(passages))
        return Answer(found=found, answer=answer, quotes=quotes, passages=passages)

    async def get(self, *, owner_id: str, document_id: str) -> Document:
        """One document, if it belongs to this person.

        Scoped by owner in the query rather than fetched and then checked, so
        there is no path where a document is loaded for somebody who should
        not see it — and a document belonging to somebody else is reported as
        missing rather than forbidden, which reveals nothing about whether it
        exists.
        """
        document = await self.db.scalar(
            select(Document).where(Document.id == document_id, Document.owner_id == owner_id)
        )
        if document is None:
            raise NotFoundError("That document could not be found.")
        return document

    async def list_for(self, *, owner_id: str) -> list[Document]:
        rows = await self.db.scalars(
            select(Document)
            .where(Document.owner_id == owner_id)
            .order_by(Document.created_at.desc())
        )
        return list(rows.all())

    async def delete(self, *, owner_id: str, document_id: str) -> None:
        """Forget it, chunks and all.

        The chunks go by cascade, and the extracted text goes with the row —
        which is the whole of what was kept, since the original file was never
        stored.
        """
        document = await self.get(owner_id=owner_id, document_id=document_id)
        await self.db.execute(delete(Document).where(Document.id == document.id))

    async def count_chunks(self, document_id: str) -> int:
        return (
            await self.db.scalar(
                select(func.count())
                .select_from(DocumentChunk)
                .where(DocumentChunk.document_id == document_id)
            )
        ) or 0

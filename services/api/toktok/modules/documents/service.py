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

import openpyxl
import pypdf
from docx import Document as DocxDocument
from pptx import Presentation
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.core.errors import NotFoundError, ValidationError
from toktok.core.ids import new_id
from toktok.db.models import (
    Attachment,
    ConversationMember,
    Document,
    DocumentChunk,
    DocumentQuestion,
    Message,
)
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

#: How much prose a scanned PDF may produce.
#:
#: Larger than a single image's budget because a scan is many pages and all of
#: them have to come back in one reply — this text is the only record of the
#: file, so anything the model leaves out can never be asked about.
SCAN_DESCRIPTION_TOKENS = 8192

#: The most that can be handed to a model inside one request.
#:
#: Gemini accepts a PDF as an inline part, which is what makes reading a scan
#: possible with no OCR dependency, but the whole request has to fit in one
#: message. `MAX_BYTES` allows a 20 MB document, so a large scan has to be
#: declined rather than attempted — the alternative is the Files API, which
#: means an upload-then-reference round trip for something a person is waiting
#: on.
INLINE_READ_BYTES = 15 * 1024 * 1024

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

# How much of a document the extraction reads.
#
# The summary used to be built from the opening four chunks, which is right
# for "what is this" and wrong for "what is the account number" — the number
# is as likely to be on page three as page one. So this reads the whole
# document up to a budget.
#
# Beyond the budget it stops, and says so rather than going quiet: `details`
# coming back empty has to mean "this document does not contain any" and not
# "we stopped reading before we got there". A four-hundred-page contract is
# allowed; pretending we read all of it is not.
EXTRACT_CHARS = 48_000

# The kinds a detail can be. Deliberately short: a taxonomy with thirty
# entries produces thirty ways to label the same thing, and a reader scanning
# for an account number does not care whether the model called it a
# "reference" or a "policy number".
DETAIL_KINDS = ("person", "organisation", "date", "amount", "identifier", "contact", "other")

FACTS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {
            "type": "string",
            "description": (
                "What this document is and what it actually says, in three or "
                "four sentences. Written for somebody who has not read it."
            ),
        },
        "key_points": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "The things that would matter a week later, one per entry. "
                "Obligations, decisions, conditions, deadlines. Not a "
                "retelling of the table of contents."
            ),
        },
        "details": {
            "type": "array",
            "description": (
                "Specific data written in the document: names, organisations, "
                "dates, amounts, account and reference numbers, phone numbers "
                "and email addresses. Only what is actually printed."
            ),
            "items": {
                "type": "object",
                "properties": {
                    "label": {
                        "type": "string",
                        "description": (
                            "What this value is, as the document names it — "
                            "'Account number', 'Policy holder', 'Due date'."
                        ),
                    },
                    "value": {
                        "type": "string",
                        "description": "The value, copied exactly. Never reformatted.",
                    },
                    "kind": {
                        "type": "string",
                        "enum": list(DETAIL_KINDS),
                        "description": "Which sort of thing it is.",
                    },
                },
                "required": ["label", "value", "kind"],
            },
        },
    },
    "required": ["summary", "key_points", "details"],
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

_FACTS_SYSTEM = (
    "You read a document and report what is in it.\n\n"
    "Copy values exactly as they are printed. An account number with spaces "
    "in it keeps the spaces; a date written '3 Mar 2026' stays in those "
    "words. Reformatting a number is how a digit gets lost, and somebody "
    "will type what you return into a form.\n\n"
    "Report only what the document contains. Do not infer a person's role "
    "that is not stated, do not compute a total that is not printed, and do "
    "not guess what an unlabelled number refers to — an empty list is a "
    "correct answer for a document that has none of these, and is far better "
    "than a plausible invention somebody then relies on.\n\n"
    "Do not editorialise."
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


#: Container formats whose text this module can read without a model.
#:
#: Only the modern zipped ones. The legacy binary formats are listed
#: separately below precisely so the refusal can name them.
OFFICE_SUFFIXES = (".docx", ".xlsx", ".pptx")

#: OLE compound files: Word 97-2003 and Excel 97-2003.
#:
#: Refused rather than read. The libraries that open these are unmaintained or
#: only partially correct, and a spreadsheet read wrongly is worse than one
#: honestly declined — somebody would ask it a question and get a confident
#: answer drawn from mangled text. The message says what to do instead, which
#: is the one thing the person can act on.
LEGACY_OFFICE_SUFFIXES = (".doc", ".xls", ".ppt")

#: How many rows of a spreadsheet are read, per sheet.
#:
#: A workbook can hold a million rows and a question is almost never about row
#: 400,000. The cap keeps one upload from producing a million chunks, and
#: `details_partial` already exists to say the reading stopped early.
MAX_SHEET_ROWS = 2_000


#: What a scanned document is asked for.
#:
#: Transcription first and foremost, because a scan *is* text — somebody
#: photographed a page of words — and the value is in the words rather than in
#: a description of the paper. Written to produce prose in reading order so the
#: chunker has paragraphs to split on, and to say when a passage cannot be made
#: out rather than inventing a plausible reading of it, which on a bill or a
#: prescription is the difference between useful and dangerous.
_READ_SCAN = (
    "This is a scanned document. Transcribe all of its text, in reading order, "
    "as plain prose. Keep headings, labels, dates, amounts, reference numbers "
    "and names exactly as written. Where a table appears, write each row on "
    "one line. Describe any stamp, signature, photograph or diagram briefly, "
    "in its place. If a passage is illegible, say so where it occurs rather "
    "than guessing at it. Do not summarise and do not add anything that is "
    "not on the page."
)


def is_image(filename: str) -> bool:
    return filename.lower().endswith(IMAGE_SUFFIXES)


def image_mime(filename: str) -> str:
    """The type to hand the vision model, from the name we were given."""
    suffix = filename.lower().rsplit(".", 1)[-1]
    return _IMAGE_MIME.get(f".{suffix}", "image/png")


def _read_docx(data: bytes) -> str:
    """A Word document's words, in reading order.

    Paragraphs and tables, because a table in a Word file is usually where the
    numbers are — an invoice total, a schedule, a list of names — and dropping
    them would make exactly the questions people ask unanswerable.

    Joined on blank lines rather than single ones: the chunker splits on
    paragraph breaks, so this is what gives a long document sensible seams
    instead of arbitrary ones.
    """
    try:
        document = DocxDocument(io.BytesIO(data))
    except Exception as exc:
        raise ValidationError("That Word document could not be opened.") from exc

    parts: list[str] = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                # Tab-separated, so a row stays one line and reads as a row.
                parts.append("\t".join(cells))
    return "\n\n".join(part for part in parts if part.strip())


def _read_xlsx(data: bytes) -> str:
    """A workbook's cells, sheet by sheet.

    `data_only=True` asks for the last computed value rather than the formula.
    A question about a spreadsheet is almost always about the number it shows,
    and `=SUM(B2:B40)` is not an answer to "what is the total". The cost is
    that a workbook saved by something which never computed its formulas reads
    as empty, which is reported as a document with no text rather than as an
    error.

    Sheet names are included because they are often the only label on a figure
    — "Q3" or "Salaries" is what makes a column of numbers mean something.
    """
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    except Exception as exc:
        raise ValidationError("That spreadsheet could not be opened.") from exc

    try:
        parts: list[str] = []
        for sheet in workbook.worksheets:
            rows: list[str] = []
            for index, row in enumerate(sheet.iter_rows(values_only=True)):
                if index >= MAX_SHEET_ROWS:
                    rows.append(f"[rows beyond the first {MAX_SHEET_ROWS} were not read]")
                    break
                cells = ["" if value is None else str(value).strip() for value in row]
                if any(cells):
                    rows.append("\t".join(cells))
            if rows:
                # One paragraph per sheet, headed by its name, so the chunker
                # keeps a sheet together rather than splitting mid-table.
                parts.append(f"Sheet: {sheet.title}\n" + "\n".join(rows))
        return "\n\n".join(parts)
    finally:
        # read_only mode holds the zip open until this is called.
        workbook.close()


def _read_pptx(data: bytes) -> str:
    """A deck's text, slide by slide.

    Every shape that has text, plus speaker notes — which are frequently where
    the actual argument of a slide lives, the slide itself being three words
    and a picture.
    """
    try:
        deck = Presentation(io.BytesIO(data))
    except Exception as exc:
        raise ValidationError("That presentation could not be opened.") from exc

    parts: list[str] = []
    for number, slide in enumerate(deck.slides, start=1):
        lines: list[str] = []
        for shape in slide.shapes:
            text = getattr(shape, "text", "")
            if text and text.strip():
                lines.append(text.strip())
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text
            if notes and notes.strip():
                lines.append(f"Notes: {notes.strip()}")
        if lines:
            parts.append(f"Slide {number}\n" + "\n".join(lines))
    return "\n\n".join(parts)


def _read_csv(data: bytes) -> str:
    """Delimited text, read as text.

    Deliberately not parsed into rows and columns with the `csv` module: the
    text is going to be chunked and embedded, and a row is already a line.
    Parsing and re-joining would only risk changing it. What this does need is
    the same decoding tolerance as any other text file.
    """
    return _decode(data)


def _decode(data: bytes) -> str:
    """Bytes to text, trying the encodings people actually have.

    The order and the guard both matter, and both exist because of a specific
    way this can go wrong.

    `utf-8-sig` before plain UTF-8, because a file Excel exported on Windows
    starts with a byte-order mark and plain UTF-8 *succeeds* on it rather than
    failing — it decodes the mark to U+FEFF and hands back text with an
    invisible character on the front, which then sits at the start of the first
    chunk and in its embedding. `utf-8-sig` strips a mark when there is one and
    reads ordinary UTF-8 unchanged when there is not.

    UTF-16 only when the file announces itself with a BOM. Notepad's "Unicode"
    save produces it, so people do have such files. It is never tried
    speculatively: UTF-16 decodes any even-length ASCII run into CJK nonsense
    without complaining, so guessing it would corrupt ordinary text.

    `cp1252` last, and its result is checked rather than trusted. A single-byte
    encoding can decode very nearly anything, which makes it a poor way to find
    out whether bytes are text at all — a UTF-16 document comes back as
    mojibake studded with NUL characters instead of being refused. So a decode
    containing NUL is rejected: no real text file holds one, and answering
    questions from mojibake is worse than declining the file.
    """
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except UnicodeError:
            # Announced UTF-16 and is not. Fall through rather than refuse
            # here; the remaining attempts may still make sense of it.
            pass

    for encoding in ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\x00" in text:
            # Decoded, but not as text. See the note above.
            continue
        return text

    raise ValidationError("That file is not readable as text.")


def needs_a_model(filename: str, text: str, size: int) -> bool:
    """Whether a parsed file deserves a second attempt by something that sees.

    Three conditions, and each is a cost or a correctness decision rather than
    a detail:

    - The parser found nothing. A file with a text layer has already been read,
      and reading it again with a model would pay twice for one answer.
    - It is a PDF. Everything else that reaches here either parsed or is a
      format no model would do better with — a corrupt .docx is corrupt.
    - It fits in one request. The model takes a PDF inline, so a file past
      that is declined rather than attempted and timed out.

    A predicate rather than three conditions inline in `ingest`, because this
    is the rule that decides whether a request costs money, and it is worth
    being able to state it exhaustively without a database.
    """
    if text.strip():
        return False
    if not filename.lower().endswith(".pdf"):
        return False
    return size <= INLINE_READ_BYTES


def extract_text(filename: str, data: bytes) -> tuple[str, int | None]:
    """The document's words, and how many pages they came from.

    Pure and synchronous: everything here reads bytes with a library. Images go
    a different way entirely — `DocumentService.ingest` hands them to a vision
    model before reaching this — and a PDF that turns out to be a scan is
    handed the same way afterwards, because by then the only thing that can
    read it is a model.

    A page count comes back only for PDFs. Nothing else here has pages in a
    sense worth counting: a spreadsheet has sheets and a deck has slides, and
    reporting either as "pages" on the card would be a small lie.
    """
    lowered = filename.lower()

    # Named before anything tries to open them, so the message is about the
    # format rather than about a zip that failed to parse.
    if lowered.endswith(LEGACY_OFFICE_SUFFIXES):
        suffix = lowered.rsplit(".", 1)[-1]
        raise ValidationError(
            f"Tok-Tok cannot read the older .{suffix} format. Open it and save "
            f"it as .{suffix}x, then upload that."
        )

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
        return _decode(data), None

    if lowered.endswith(".csv"):
        return _read_csv(data), None

    if lowered.endswith(".docx"):
        return _read_docx(data), None

    if lowered.endswith(".xlsx"):
        return _read_xlsx(data), None

    if lowered.endswith(".pptx"):
        return _read_pptx(data), None

    if is_image(lowered):
        # Reached only if something bypassed `DocumentService.ingest`, which
        # routes images to the vision model before it gets here. Named
        # explicitly so the message is about the route rather than the file.
        raise ValidationError("Images are read by the vision model, not by extract_text().")

    raise ValidationError(
        "Tok-Tok can read PDFs, Word documents, spreadsheets, presentations, "
        "text, Markdown, CSV and images."
    )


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

    async def ingest(
        self,
        *,
        owner_id: str,
        filename: str,
        data: bytes,
        attachment_id: str | None = None,
    ) -> Document:
        """Read the file, remember it, and index it for questions.

        Done inline rather than queued. A person who has just uploaded a
        contract is waiting to ask about it, and a job that returns them to a
        list with a spinner on it is a worse answer than fifteen seconds of
        honest work. The cost is a slow request; the cap on file size is what
        bounds it.

        `attachment_id` is set when the file came from a message rather than
        from the Documents screen, and it changes two things. The bytes stay in
        object storage, so this document can be read again later — a direct
        upload keeps only its text and can never be re-chunked. And the column
        is unique, so it is also the record that this attachment has already
        been analysed: `for_attachment` reads it to keep a second request from
        paying for a second model call.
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
            text = await self.llm.read_file(
                data,
                mime_type=image_mime(filename),
                instruction=_READ_IMAGE,
                max_tokens=IMAGE_DESCRIPTION_TOKENS,
            )
            pages = None
        else:
            text, pages = extract_text(filename, data)

            # A scan: pages that are pictures of words. `extract_text` returns
            # nothing for one, and nothing is what it used to stay — the
            # document was stored with "It may be a scan" and could never be
            # asked anything. A photographed bill or a posted-in form is
            # exactly the kind of file people have, so it is worth a second
            # attempt by something that can see.
            #
            # The same call that reads images, with the PDF's own mime type.
            # No rasterising and no OCR dependency: the model takes a PDF part
            # directly, and reading the whole file at once keeps text that
            # runs across a page break together, which page images would cut.
            if needs_a_model(filename, text, len(data)):
                log.info("documents.reading_scan", pages=pages)
                text = await self.llm.read_file(
                    data,
                    mime_type="application/pdf",
                    instruction=_READ_SCAN,
                    max_tokens=SCAN_DESCRIPTION_TOKENS,
                )
        pieces = chunk(text)

        document = Document(
            id=new_id(),
            owner_id=owner_id,
            attachment_id=attachment_id,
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

        await self._read_for_facts(document, text)
        document.status = "ready"
        log.info("documents.ingested", document_id=document.id, chunks=len(pieces), pages=pages)
        return document

    async def _read_for_facts(self, document: Document, text: str) -> None:
        """One call for what this is, what matters in it, and what it states.

        One rather than three. The model is already holding the document;
        asking it three times for three views of the same text costs three
        times as much and invites three slightly different readings of it.

        Reads the whole document up to `EXTRACT_CHARS`. The summary this
        replaces read only the opening four chunks, which answers "what is
        this" perfectly well and cannot answer "what is the account number"
        at all — that number is as likely to be on page three as page one.

        A failure here leaves the document fully answerable. Everything the
        extraction produces is a convenience over text that is already
        chunked, embedded and searchable, so losing an upload because one
        call timed out would be the wrong trade — the same reasoning the
        recordings pipeline uses to keep a transcript whose summary failed.
        """
        body = text.strip()
        if not body:
            return

        document.details_partial = len(body) > EXTRACT_CHARS
        try:
            result = await self.llm.extract(
                system=_FACTS_SYSTEM,
                prompt=body[:EXTRACT_CHARS],
                schema=FACTS_SCHEMA,
                max_tokens=2048,
            )
        except Exception as exc:
            log.info("documents.facts_skipped", error=type(exc).__name__)
            # Cleared rather than left set: `details_partial` true beside an
            # empty `details` would read as "we stopped early", when in fact
            # we never started.
            document.details_partial = False
            return

        data = result.data
        document.summary = str(data.get("summary") or "").strip() or None
        document.key_points = [
            point for raw in (data.get("key_points") or []) if (point := str(raw).strip())
        ]
        document.details = _clean_details(data.get("details"))
        log.info(
            "documents.facts",
            document_id=document.id,
            points=len(document.key_points),
            details=len(document.details),
            partial=document.details_partial,
        )

    async def ask(self, *, user_id: str, document_id: str, question: str) -> Answer:
        """Answer from this document, or say that it does not say."""
        question = question.strip()
        if not question:
            raise ValidationError("Ask a question first.")

        document = await self.get(user_id=user_id, document_id=document_id)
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
            # Recorded even so. From the asker's side this is a question that
            # was asked and got nothing back, and a history that silently
            # drops those reads as the question never having been sent.
            await self._remember(
                document_id=document.id,
                user_id=user_id,
                question=question,
                found=False,
                answer="",
                quotes=[],
            )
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

        await self._remember(
            document_id=document.id,
            user_id=user_id,
            question=question,
            found=found,
            answer=answer,
            quotes=quotes,
        )

        log.info("documents.answered", document_id=document.id, found=found, passages=len(passages))
        return Answer(found=found, answer=answer, quotes=quotes, passages=passages)

    async def _remember(
        self,
        *,
        document_id: str,
        user_id: str,
        question: str,
        found: bool,
        answer: str,
        quotes: list[str],
    ) -> None:
        """Keep the exchange, against the person who asked.

        Deliberately not fatal. The answer is already in hand and on its way
        back; failing the request because the history could not be written
        would turn a lost row into a lost answer, which is the worse of the
        two by a distance.

        `passages` are not stored. They are the raw chunks the search
        returned — several kilobytes per question, shown so somebody can
        check the answer against them in the moment. The quotes are the part
        worth keeping.
        """
        try:
            self.db.add(
                DocumentQuestion(
                    id=new_id(),
                    document_id=document_id,
                    user_id=user_id,
                    question=question,
                    # NULL rather than "" when nothing was found: the column
                    # means "what the model said", and it said nothing.
                    answer=answer or None,
                    found=found,
                    quotes=quotes,
                )
            )
            await self.db.flush()
        except Exception:
            log.warning("documents.question_not_recorded", document_id=document_id)

    async def history(self, *, user_id: str, document_id: str) -> list[DocumentQuestion]:
        """This person's questions about this document, oldest first.

        `get` first, and not as a formality: it is what establishes that this
        person may see the document at all — owner, or a member of the
        conversation its attachment was sent to. Without it, an id would be
        enough to read somebody else's history.

        Then filtered by `user_id` as well. Both halves are needed and they
        check different things: the first that you may look at this document,
        the second that these are your own questions about it.
        """
        document = await self.get(user_id=user_id, document_id=document_id)
        rows = await self.db.scalars(
            select(DocumentQuestion)
            .where(
                DocumentQuestion.document_id == document.id,
                DocumentQuestion.user_id == user_id,
            )
            .order_by(DocumentQuestion.created_at, DocumentQuestion.id)
        )
        return list(rows)

    async def for_attachment(self, *, attachment_id: str) -> Document | None:
        """The analysis of this attachment, if one has been made.

        This is what keeps a second request free. Analysis is on demand — a
        person taps "Understand this image" — and in a group several people
        will tap it on the same picture. Reading it again each time would pay a
        vision call per tap for an answer already stored, and `attachment_id`
        is unique precisely so there can only ever be one.

        Deliberately not filtered by owner. The first person to ask owns the
        row, and everybody else in the conversation gets the same reading of
        the same file they can all already see. Filtering here would mean a
        second member paying for a duplicate analysis and getting a slightly
        different wording of it — worse on both counts.

        Access control is the caller's business and happens before this: the
        attachment is only reachable through `MediaService.readable`, which
        requires membership of the conversation it was sent to.
        """
        document: Document | None = await self.db.scalar(
            select(Document).where(Document.attachment_id == attachment_id)
        )
        return document

    async def get(self, *, user_id: str, document_id: str) -> Document:
        """One document, if this person may read it.

        `user_id`, not `owner_id`, and the rename is the point. There are two
        ways to be allowed, and only one of them is ownership:

        - the document was uploaded directly, in which case its owner is the
          only person it was ever for;
        - it is the reading of a file sent to a conversation, in which case
          everybody in that conversation may read it. They can all already
          open the message; a description of what is in it discloses nothing
          the file does not.

        Calling the parameter `owner_id` while admitting non-owners would be
        misleading in exactly the direction that matters.

        Both conditions are in the query rather than fetched and then checked,
        which is the property the original version had and worth keeping: there
        is no path where a document is loaded for somebody who should not see
        it. A document somebody may not read is reported as missing rather than
        forbidden, which reveals nothing about whether it exists.

        The joins are outer because most documents have no attachment, and an
        inner join would quietly make every direct upload unreadable.
        """
        document = await self.db.scalar(
            select(Document)
            .outerjoin(Attachment, Attachment.id == Document.attachment_id)
            .outerjoin(Message, Message.id == Attachment.message_id)
            .outerjoin(
                ConversationMember,
                and_(
                    ConversationMember.conversation_id == Message.conversation_id,
                    ConversationMember.user_id == user_id,
                ),
            )
            .where(
                Document.id == document_id,
                or_(
                    Document.owner_id == user_id,
                    ConversationMember.user_id.is_not(None),
                ),
            )
        )
        if document is None:
            raise NotFoundError("That document could not be found.")
        return document

    async def owned(self, *, owner_id: str, document_id: str) -> Document:
        """One document, only if it belongs to this person.

        Separate from `get` on purpose. `get` admits anybody in the
        conversation, which is right for reading and wrong for anything that
        changes or removes the thing — a member deleting the shared reading of
        a file would take it away from everybody else, and widening `get`
        without this would have granted exactly that by accident.
        """
        document = await self.db.scalar(
            select(Document).where(Document.id == document_id, Document.owner_id == owner_id)
        )
        if document is None:
            raise NotFoundError("That document could not be found.")
        return document

    async def list_for(self, *, owner_id: str) -> list[Document]:
        """The documents somebody uploaded to the Documents screen.

        Readings of chat attachments are deliberately absent. They belong to
        the conversation the file was sent to and are reached from the thread,
        and listing them here would be wrong in two ways: a file somebody else
        sent would appear among *your* documents, and in a group only whoever
        happened to ask first would see it listed — an asymmetry that means
        nothing to anybody.
        """
        rows = await self.db.scalars(
            select(Document)
            .where(Document.owner_id == owner_id, Document.attachment_id.is_(None))
            .order_by(Document.created_at.desc())
        )
        return list(rows.all())

    async def delete(self, *, owner_id: str, document_id: str) -> None:
        """Forget it, chunks and all.

        The chunks go by cascade, and the extracted text goes with the row —
        which is the whole of what was kept, since the original file was never
        stored.

        Owner-only, through `owned` rather than `get`: `get` admits anybody in
        the conversation, and a member deleting the shared reading of a file
        would take it away from everybody else.

        And a reading that came from a message cannot be deleted here at all,
        by its owner either. It is scoped to the conversation rather than to
        the person who happened to ask for it first, so removing it
        individually is both lossy for everyone else and pointless — the next
        member to tap would simply pay for it again. It goes when the message
        goes, by cascade from the attachment row.
        """
        document = await self.owned(owner_id=owner_id, document_id=document_id)
        if document.attachment_id is not None:
            raise ValidationError(
                "This was read from a file in a conversation. Delete the message to remove it."
            )
        await self.db.execute(delete(Document).where(Document.id == document.id))

    async def count_chunks(self, document_id: str) -> int:
        return (
            await self.db.scalar(
                select(func.count())
                .select_from(DocumentChunk)
                .where(DocumentChunk.document_id == document_id)
            )
        ) or 0


def _clean_details(raw: object) -> list[dict[str, str]]:
    """Keep only details that are actually usable, and a `kind` we recognise.

    Three things are thrown away here, each for its own reason.

    A detail with no value is not a detail. Models occasionally emit a label
    for a field they went looking for and did not find — "Account number" with
    an empty string beside it — and showing that on screen reads as an account
    number the document has, rendered badly.

    An unrecognised `kind` becomes `other` rather than being dropped. The
    value is still correct and still worth showing; only the icon beside it is
    in doubt, and discarding a real account number because the model called it
    a "reference" would lose the thing somebody came for.

    Duplicates go. The same number printed in a header and a footer is one
    fact, and a list that repeats itself reads as a longer document rather
    than a repetitive one.
    """
    if not isinstance(raw, list):
        return []

    cleaned: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "").strip()
        value = str(item.get("value") or "").strip()
        if not label or not value:
            continue

        kind = str(item.get("kind") or "").strip().lower()
        if kind not in DETAIL_KINDS:
            kind = "other"

        key = (label.casefold(), value.casefold())
        if key in seen:
            continue
        seen.add(key)
        cleaned.append({"label": label[:120], "value": value[:400], "kind": kind})

    return cleaned

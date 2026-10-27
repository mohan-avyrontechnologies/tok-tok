"""Reading a document into answerable pieces.

The pure half of the documents feature: turning a file into text, and text
into chunks. No database, no model, no network — which is why these run in
the default suite.

Chunking is the part worth pinning. It has no visible failure mode: a bad
split does not raise, it just means the sentence that answered the question
was cut in half and neither half retrieved. Nobody reports that as a bug —
they report that the app "didn't find it".
"""

from __future__ import annotations

import io
from typing import Any

import openpyxl
import pypdf
import pytest
from docx import Document as Docx
from docx.document import Document as DocxFile
from httpx import AsyncClient
from pptx import Presentation
from pptx.presentation import Presentation as PptxFile
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fake_llm import FakeLlmBase
from toktok.core.errors import ValidationError
from toktok.core.ids import new_id
from toktok.db.models import EMBEDDING_DIM, User
from toktok.db.session import session_scope
from toktok.modules.documents.service import (
    CHUNK_CHARS,
    CHUNK_OVERLAP,
    DETAIL_KINDS,
    FACTS_SCHEMA,
    INLINE_READ_BYTES,
    MAX_SHEET_ROWS,
    DocumentService,
    _clean_details,
    chunk,
    extract_text,
    image_mime,
    is_image,
    needs_a_model,
)
from toktok.modules.media.rules import kind_for
from toktok.providers.interfaces import StructuredResult


def a_pdf(pages: list[str]) -> bytes:
    """A real PDF with `len(pages)` blank pages.

    Real rather than a fixture file, and blank because what these tests need
    from a PDF is its page count and that `pypdf` opens it — laying down text
    would need a font and would be testing `pypdf`, not us.
    """
    writer = pypdf.PdfWriter()
    for _ in pages:
        writer.add_blank_page(width=612, height=792)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def a_pdf_with_text(body: str) -> bytes:
    """A PDF carrying a real text layer, written by hand.

    `a_pdf` above produces blank pages — its own docstring says so, and the
    strings it takes only set the page count. That is fine for everything it
    was written for, and useless for the one question the scan branch turns
    on: does a PDF the parser *can* read get sent to a model anyway.

    So this assembles the smallest file that answers it — a catalogue, a page
    tree, one page, a font, and a content stream with a single `Tj` — rather
    than checking in an opaque binary. pypdf has no writer for text, which is
    why this is raw PDF syntax and not three lines of library calls.
    """
    stream = f"BT /F1 12 Tf 72 720 Td ({body}) Tj ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + obj + b"\nendobj\n"

    # The cross-reference table has to state each object's byte offset, which
    # is why they were collected above rather than computed afterwards.
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n".encode()
    out += b"%%EOF\n"
    return bytes(out)


def _docx_bytes(document: DocxFile) -> bytes:
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _xlsx_bytes(workbook: openpyxl.Workbook) -> bytes:
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _pptx_bytes(deck: PptxFile) -> bytes:
    buffer = io.BytesIO()
    deck.save(buffer)
    return buffer.getvalue()


class TestExtractText:
    def test_plain_text_comes_back_whole(self) -> None:
        text, pages = extract_text("notes.txt", b"the notice period is thirty days")

        assert text == "the notice period is thirty days"
        assert pages is None

    def test_markdown_is_read_as_text(self) -> None:
        text, _ = extract_text("README.md", b"# Title\n\nbody")
        assert "Title" in text

    def test_a_pdf_reports_its_page_count(self) -> None:
        _, pages = extract_text("blank.pdf", a_pdf(["", "", ""]))
        assert pages == 3

    def test_an_unreadable_encoding_is_refused(self) -> None:
        """Bytes that are not text in any encoding worth trying.

        This used bytes beginning with a UTF-16 byte-order mark, and once
        UTF-16 was handled they became readable — correctly, because a
        file announcing itself as UTF-16 and containing valid UTF-16
        cannot be told apart from a real one holding Chinese. So the case
        uses bytes that genuinely are not text, which is what it is about.
        """
        with pytest.raises(ValidationError, match="not readable as text"):
            extract_text("notes.txt", bytes.fromhex("89504e470d0a1a0a") + b"\x00" * 20)

    def test_an_unsupported_type_says_what_is_supported(self) -> None:
        # The sentence has grown twice: once when images became readable by
        # a vision model, and again when Word, Excel, PowerPoint and CSV
        # did. This used `.xlsx` as its example of unsupported, which it no
        # longer is — so the example had to change with the message.
        with pytest.raises(ValidationError, match="Word documents, spreadsheets"):
            extract_text("archive.zip", b"PK\x03\x04")

    def test_a_file_that_is_not_a_pdf_is_refused_clearly(self) -> None:
        """Named .pdf but isn't. The message should name the file, not the
        library that failed to parse it."""
        with pytest.raises(ValidationError, match="could not be opened"):
            extract_text("broken.pdf", b"this is not a pdf at all")


class TestChunking:
    def test_short_text_is_one_chunk(self) -> None:
        assert chunk("a single short paragraph") == ["a single short paragraph"]

    def test_empty_text_produces_nothing(self) -> None:
        """A scanned PDF extracts to nothing. It must not become one empty
        chunk that embeds to a meaningless vector."""
        assert chunk("") == []
        assert chunk("   \n\n  \t ") == []

    def test_paragraphs_are_kept_together_while_they_fit(self) -> None:
        text = "First paragraph.\n\nSecond paragraph.\n\nThird paragraph."
        assert chunk(text) == [text.replace("\n\n", "\n\n")]

    def test_a_long_document_is_split(self) -> None:
        paragraph = "This sentence is repeated to make a long paragraph. " * 10
        text = "\n\n".join([paragraph] * 6)

        pieces = chunk(text)

        assert len(pieces) > 1
        assert all(piece.strip() for piece in pieces)

    def test_no_chunk_greatly_exceeds_the_limit(self) -> None:
        """The cap is what keeps a retrieved passage mostly relevant."""
        text = "\n\n".join(["Sentence about the notice period. " * 12] * 8)

        for piece in chunk(text):
            # The paragraph-preferring split can overshoot by the tail it
            # carries, never by a whole chunk.
            assert len(piece) <= CHUNK_CHARS + CHUNK_OVERLAP + 200

    def test_a_single_huge_paragraph_is_still_split(self) -> None:
        """A document with no blank lines at all — badly formatted, still
        worth reading."""
        pieces = chunk("word " * 4000)

        assert len(pieces) > 1
        assert all(len(piece) <= CHUNK_CHARS + CHUNK_OVERLAP for piece in pieces)

    def test_nothing_is_lost_from_the_middle(self) -> None:
        """The failure this guards is invisible.

        A chunker that drops a paragraph produces a document that answers
        every question except one, and nobody can tell which.
        """
        marker = "THE NOTICE PERIOD IS THIRTY DAYS"
        filler = "Filler sentence that exists only to take up room. " * 12
        text = "\n\n".join([filler, filler, marker, filler, filler])

        assert any(marker in piece for piece in chunk(text))

    def test_every_paragraph_survives_somewhere(self) -> None:
        paragraphs = [f"Paragraph number {n} with distinctive text." for n in range(40)]
        pieces = chunk("\n\n".join(paragraphs))

        joined = " ".join(pieces)
        for paragraph in paragraphs:
            assert paragraph in joined


class TestImagesTakeTheOtherRoute:
    """An image is a document whose text a vision model read.

    Everything after that first step is shared — the same chunker, the same
    embeddings, the same retrieval and the same ability to answer "this does
    not say". These tests cover the fork itself: which files go which way,
    and that `extract_text` never quietly treats a PNG as unreadable text.
    """

    @pytest.mark.parametrize(
        "filename",
        ["shot.png", "photo.JPG", "scan.jpeg", "animation.gif", "picture.webp"],
    )
    def test_images_are_recognised(self, filename: str) -> None:
        assert is_image(filename)

    @pytest.mark.parametrize("filename", ["contract.pdf", "notes.txt", "README.md"])
    def test_documents_are_not_images(self, filename: str) -> None:
        assert not is_image(filename)

    @pytest.mark.parametrize(
        ("filename", "expected"),
        [
            ("a.png", "image/png"),
            ("a.jpg", "image/jpeg"),
            ("a.jpeg", "image/jpeg"),
            ("a.GIF", "image/gif"),
            ("a.webp", "image/webp"),
        ],
    )
    def test_the_type_handed_to_the_model_comes_from_the_name(
        self, filename: str, expected: str
    ) -> None:
        """jpg and jpeg are the same format under two names, and a model
        told `image/jpg` rejects it."""
        assert image_mime(filename) == expected

    def test_extract_text_refuses_an_image_rather_than_calling_it_unreadable(self) -> None:
        """The route, not the file, is what is wrong here.

        `ingest` sends images to the vision model before `extract_text` is
        reached, so arriving with one means something bypassed it. Saying
        "not readable as text" would send somebody to look at the PNG.
        """
        with pytest.raises(ValidationError, match="vision model"):
            # Content is irrelevant: the refusal is by filename, before the
            # bytes are looked at. Plain text keeps the escapes out of it.
            extract_text("screenshot.png", b"not actually a png")

    def test_the_refusal_for_a_real_unsupported_type_still_lists_images(self) -> None:
        with pytest.raises(ValidationError, match="image"):
            # `.xlsx` was the example and is readable now, so the example
            # had to become something that genuinely is not.
            extract_text("archive.zip", b"PK\x03\x04 not a document")


class TestCleaningExtractedDetails:
    """What the model returns, before it reaches a person.

    These are the values somebody retypes into a form — an account number, a
    policy holder, a due date. The cost of a wrong one is not a bad answer, it
    is a payment sent to the wrong place, so what arrives is checked rather
    than trusted.
    """

    def test_a_plain_detail_survives_intact(self) -> None:
        assert _clean_details(
            [{"label": "Account number", "value": "1234 5678 9012", "kind": "identifier"}]
        ) == [{"label": "Account number", "value": "1234 5678 9012", "kind": "identifier"}]

    def test_spacing_inside_a_value_is_never_tidied(self) -> None:
        """The spaces are part of the number as printed.

        Somebody is going to compare this against a bank statement character
        by character, and a helpfully normalised account number is a wrong
        one.
        """
        detail = _clean_details(
            [{"label": "IBAN", "value": "GB29 NWBK 6016 1331 9268 19", "kind": "identifier"}]
        )

        assert detail[0]["value"] == "GB29 NWBK 6016 1331 9268 19"

    def test_a_label_with_no_value_is_dropped(self) -> None:
        """A field the model went looking for and did not find.

        Shown, it reads as an account number the document has and we rendered
        badly — which is worse than not listing it.
        """
        assert (
            _clean_details([{"label": "Account number", "value": "", "kind": "identifier"}]) == []
        )

    def test_a_value_with_no_label_is_dropped(self) -> None:
        # A number with nothing saying what it is cannot be acted on.
        assert _clean_details([{"label": "", "value": "48211", "kind": "identifier"}]) == []

    def test_an_unknown_kind_becomes_other_rather_than_vanishing(self) -> None:
        """The value is still right; only the category is in doubt.

        Discarding a real account number because the model invented a kind
        would lose the thing somebody came for.
        """
        detail = _clean_details(
            [{"label": "Reference", "value": "XY-99", "kind": "invoice_reference"}]
        )

        assert detail == [{"label": "Reference", "value": "XY-99", "kind": "other"}]

    def test_the_same_fact_printed_twice_is_listed_once(self) -> None:
        # A number in a header and again in a footer is one fact.
        assert (
            len(
                _clean_details(
                    [
                        {"label": "Invoice", "value": "INV-1", "kind": "identifier"},
                        {"label": "invoice", "value": "inv-1", "kind": "identifier"},
                    ]
                )
            )
            == 1
        )

    def test_two_different_values_under_one_label_both_survive(self) -> None:
        # A contract with two signatories has two names under "Signatory".
        assert (
            len(
                _clean_details(
                    [
                        {"label": "Signatory", "value": "A Patel", "kind": "person"},
                        {"label": "Signatory", "value": "R Kumar", "kind": "person"},
                    ]
                )
            )
            == 2
        )

    def test_junk_in_place_of_a_list_produces_nothing(self) -> None:
        # Structured output is validated, but this runs on whatever arrives.
        for junk in (None, "details", 7, {"label": "x"}):
            assert _clean_details(junk) == []

    def test_a_non_dict_entry_is_skipped_without_losing_the_rest(self) -> None:
        assert (
            len(
                _clean_details(
                    ["nonsense", {"label": "Due", "value": "3 Mar 2026", "kind": "date"}]
                )
            )
            == 1
        )

    def test_absurdly_long_values_are_bounded(self) -> None:
        # A model that pastes a page into one field must not put a page into
        # a row somebody scrolls past.
        detail = _clean_details([{"label": "L" * 500, "value": "V" * 2000, "kind": "other"}])

        assert len(detail[0]["label"]) <= 120
        assert len(detail[0]["value"]) <= 400


class TestTheExtractionSchema:
    def test_every_kind_the_cleaner_accepts_is_offered_to_the_model(self) -> None:
        """The two lists have to agree.

        A kind in the schema but not the cleaner gets silently rewritten to
        `other`; a kind in the cleaner but not the schema is never produced.
        Either way the disagreement is invisible until somebody notices the
        icons are all the same.
        """
        offered = FACTS_SCHEMA["properties"]["details"]["items"]["properties"]["kind"]["enum"]

        assert sorted(offered) == sorted(DETAIL_KINDS)

    def test_the_schema_asks_for_all_three_outputs(self) -> None:
        assert set(FACTS_SCHEMA["required"]) == {"summary", "key_points", "details"}

    def test_a_detail_cannot_come_back_half_formed(self) -> None:
        item = FACTS_SCHEMA["properties"]["details"]["items"]
        assert set(item["required"]) == {"label", "value", "kind"}


class TestOfficeFormats:
    """Word, Excel and PowerPoint, which were accepted and unreadable.

    All three were on the media allowlist from the day attachments shipped, so
    somebody could send a .docx in a conversation and watch it arrive — and
    neither the thread nor the Documents section could say one word about what
    was in it. `extract_text` handled PDF, text and Markdown and nothing else.

    The tests build each file with the same library that reads it. That is
    circular in the narrow sense, and it is the right trade: a checked-in
    binary fixture is opaque, cannot be adjusted when a case needs one more
    row, and tells a reader nothing about what is being asserted.
    """

    def test_a_word_document_gives_up_its_paragraphs(self) -> None:
        document = Docx()
        document.add_paragraph("The notice period is thirty days.")
        document.add_paragraph("Either party may terminate.")

        text, pages = extract_text("contract.docx", _docx_bytes(document))

        assert "notice period is thirty days" in text
        assert "Either party may terminate" in text
        # Pages are a PDF idea. A Word file has no page count until something
        # lays it out, and reporting one would be a small invention.
        assert pages is None

    def test_a_table_in_a_word_document_is_read(self) -> None:
        """Where the numbers usually are.

        An invoice, a schedule, a rent receipt — the figure somebody wants is
        in a table far more often than in a sentence, so dropping tables would
        leave exactly the common question unanswerable.
        """
        document = Docx()
        table = document.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "Item"
        table.cell(0, 1).text = "Amount"
        table.cell(1, 0).text = "Hosting"
        table.cell(1, 1).text = "4,200"

        text, _ = extract_text("invoice.docx", _docx_bytes(document))

        assert "Hosting" in text
        assert "4,200" in text

    def test_a_spreadsheet_names_each_sheet(self) -> None:
        """A column of numbers means nothing without the label on the tab."""
        workbook = openpyxl.Workbook()
        first = workbook.active
        first.title = "Q3"
        first["A1"] = "Revenue"
        first["B1"] = 125000
        second = workbook.create_sheet("Salaries")
        second["A1"] = "Dev"
        second["B1"] = 90000

        text, pages = extract_text("book.xlsx", _xlsx_bytes(workbook))

        assert "Sheet: Q3" in text
        assert "125000" in text
        assert "Sheet: Salaries" in text
        assert "90000" in text
        assert pages is None

    def test_a_spreadsheet_gives_values_not_formulas(self) -> None:
        """`=SUM(B2:B40)` is not an answer to "what is the total".

        `data_only=True` asks for the last computed value. This writes one
        directly, because openpyxl does not evaluate formulas — which is the
        same reason the reader cannot invent a value for a workbook that was
        never opened by a spreadsheet application.
        """
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet["A1"] = "Total"
        sheet["B1"] = 4200

        text, _ = extract_text("total.xlsx", _xlsx_bytes(workbook))

        assert "4200" in text
        assert "=SUM" not in text

    def test_a_very_wide_spreadsheet_stops_at_the_row_cap(self) -> None:
        """A workbook can hold a million rows; a question is about one of them.

        The cap keeps a single upload from becoming a million chunks, and says
        so in the text rather than truncating silently.
        """
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        for row in range(MAX_SHEET_ROWS + 50):
            sheet.cell(row=row + 1, column=1, value=f"row-{row}")

        text, _ = extract_text("long.xlsx", _xlsx_bytes(workbook))

        assert "row-0" in text
        assert f"row-{MAX_SHEET_ROWS + 40}" not in text
        assert "were not read" in text

    def test_a_presentation_is_read_slide_by_slide(self) -> None:
        deck = Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        slide.shapes.title.text = "Launch plan"

        text, pages = extract_text("deck.pptx", _pptx_bytes(deck))

        assert "Slide 1" in text
        assert "Launch plan" in text
        assert pages is None

    def test_speaker_notes_are_read_too(self) -> None:
        """Often where the argument actually lives.

        A slide is three words and a picture; the reasoning is in the notes.
        """
        deck = Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        slide.shapes.title.text = "Q3"
        slide.notes_slide.notes_text_frame.text = "Revenue missed by eleven percent"

        text, _ = extract_text("deck.pptx", _pptx_bytes(deck))

        assert "Revenue missed by eleven percent" in text

    @pytest.mark.parametrize(
        "filename, matches",
        [
            ("notes.docx", "Word document could not be opened"),
            ("book.xlsx", "spreadsheet could not be opened"),
            ("deck.pptx", "presentation could not be opened"),
        ],
    )
    def test_a_file_that_is_not_what_it_claims_is_refused_clearly(
        self, filename: str, matches: str
    ) -> None:
        """The message names the file, not the library that failed on it."""
        with pytest.raises(ValidationError, match=matches):
            extract_text(filename, b"PK\x03\x04 not really a document")


class TestLegacyOfficeIsRefused:
    """.doc, .xls and .ppt, declined rather than half-read.

    The libraries that open OLE compound files are unmaintained or only
    partially correct, and a spreadsheet read wrongly is worse than one
    honestly declined: somebody would ask it a question and get a confident
    answer drawn from mangled text.

    They are also gone from the media allowlist, so one cannot be attached in
    the first place — this is the second line of defence, for a file that
    reaches the Documents upload directly.
    """

    @pytest.mark.parametrize("suffix", ["doc", "xls", "ppt"])
    def test_the_message_says_what_to_do_instead(self, suffix: str) -> None:
        with pytest.raises(ValidationError, match=f"older .{suffix} format"):
            # The OLE magic number, so the file really is what it claims.
            extract_text(f"old.{suffix}", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")

    @pytest.mark.parametrize("suffix", ["doc", "xls", "ppt"])
    def test_it_names_the_format_to_save_as(self, suffix: str) -> None:
        with pytest.raises(ValidationError, match=f".{suffix}x"):
            extract_text(f"old.{suffix}", b"\xd0\xcf\x11\xe0")

    @pytest.mark.parametrize(
        "mime",
        [
            "application/msword",
            "application/vnd.ms-excel",
            "application/vnd.ms-powerpoint",
        ],
    )
    def test_they_cannot_be_attached_either(self, mime: str) -> None:
        """Removed from the allowlist, so no upload ticket is ever issued.

        Leaving them accepted while nothing could read them is what produced
        the original problem: a file that arrives, renders, and cannot be
        asked about.
        """
        assert kind_for(mime) is None

    @pytest.mark.parametrize(
        "mime",
        [
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            "text/csv",
            "application/pdf",
        ],
    )
    def test_the_modern_formats_are_still_accepted(self, mime: str) -> None:
        assert kind_for(mime) == "document"


class TestDelimitedAndEncodedText:
    def test_a_csv_is_read_as_text(self) -> None:
        """Not parsed into rows: the text is about to be chunked, and a row is
        already a line. Parsing and re-joining would only risk changing it."""
        text, pages = extract_text("bill.csv", b"item,amount\nhosting,4200\n")

        assert "item,amount" in text
        assert "hosting,4200" in text
        assert pages is None

    def test_the_excel_byte_order_mark_does_not_survive(self) -> None:
        """The bug this ordering exists to prevent.

        Excel on Windows writes a BOM when it exports a CSV. Plain UTF-8
        *succeeds* on such a file rather than failing — it decodes the mark to
        U+FEFF — so trying UTF-8 first leaves an invisible character on the
        front of the text, and therefore at the start of the first chunk and
        in its embedding. `utf-8-sig` strips it and reads ordinary UTF-8
        unchanged.
        """
        text, _ = extract_text("bill.csv", "﻿item,amount\n".encode())

        assert not text.startswith("﻿")
        assert text.startswith("item,amount")

    def test_plain_utf8_is_unaffected_by_that_ordering(self) -> None:
        text, _ = extract_text("notes.txt", "सूचना अवधि".encode())
        assert text == "सूचना अवधि"

    def test_a_windows_encoded_file_is_still_read(self) -> None:
        """cp1252 is the other thing Excel does."""
        text, _ = extract_text("bill.csv", b"caf\xe9,4200\n")
        assert "4200" in text


class TestEncodingsPeopleActuallyHave:
    """How bytes become text, and when they should not.

    Each case here is a way the decoder went wrong or could: a mark that
    survives, a UTF-16 file read as mojibake, and binary accepted as prose.
    All three end the same way if unchecked — nonsense gets chunked, embedded,
    and answered from with confidence.
    """

    def test_a_utf16_file_is_read_properly_not_as_mojibake(self) -> None:
        """Notepad's "Unicode" save, which people do have.

        Before UTF-16 was handled, cp1252 decoded such a file into mojibake
        studded with NUL characters and the upload succeeded — which is worse
        than refusing it, because the document then answers questions wrongly
        rather than not at all.
        """
        text, _ = extract_text("notes.txt", "the notice period is thirty days".encode("utf-16"))

        assert text == "the notice period is thirty days"

    def test_utf16_is_not_guessed_without_a_mark(self) -> None:
        """It is only tried when the file announces itself.

        UTF-16 decodes any even-length run of ASCII into CJK without
        complaining, so guessing it would quietly corrupt ordinary text. A
        BOM-less UTF-16BE file is genuinely ambiguous and is declined.
        """
        with pytest.raises(ValidationError, match="not readable as text"):
            extract_text("notes.txt", "hello".encode("utf-16-be"))

    def test_binary_is_refused_rather_than_decoded_by_cp1252(self) -> None:
        """cp1252 can decode very nearly anything, so its result is checked.

        A decode containing NUL is rejected: no real text file holds one.
        Without that guard a PNG uploaded as `.txt` becomes a document full of
        mojibake that reports itself ready to answer questions.
        """
        png = bytes.fromhex("89504e470d0a1a0a") + b"\x00" * 32

        with pytest.raises(ValidationError, match="not readable as text"):
            extract_text("notes.txt", png)

    def test_an_ordinary_utf8_file_is_untouched(self) -> None:
        """The common case, which none of the above may disturb."""
        text, _ = extract_text("notes.txt", "सूचना अवधि तीस दिन".encode())
        assert text == "सूचना अवधि तीस दिन"


class ReadingLlm(FakeLlmBase):
    """An LLM that records what it was asked to look at.

    Records rather than asserts, so a test can say "this file was never sent to
    a model" — which is the thing worth pinning about the scan branch, and not
    something an exception-raising fake can express.
    """

    name = "fake"

    def __init__(self, reads: str = "") -> None:
        self._reads = reads
        #: The mime type of every file handed over, in order.
        self.files_read: list[str] = []
        #: The instruction each one came with.
        self.instructions: list[str] = []

    async def read_file(
        self,
        data: bytes,
        *,
        mime_type: str,
        instruction: str,
        max_tokens: int = 1024,
    ) -> str:
        self.files_read.append(mime_type)
        self.instructions.append(instruction)
        return self._reads

    async def embed(self, texts: list[str], *, task: str = "document") -> list[list[float]]:
        return [[0.0] * EMBEDDING_DIM for _ in texts]

    async def extract(
        self, *, system: str, prompt: str, schema: dict[str, Any], max_tokens: int = 1024
    ) -> StructuredResult:
        # The facts pass. Deliberately empty: these tests are about which file
        # reached which model, and a summary would only add noise.
        return StructuredResult(data={}, model="fake", input_tokens=0, output_tokens=0)

    async def read_audio(
        self, audio: bytes, *, mime_type: str, instruction: str, max_tokens: int = 1024
    ) -> str:
        raise AssertionError("documents never transcribe audio")


async def a_user(db: AsyncSession) -> str:
    """Somebody to own the document.

    A bare row: `documents.owner_id` is a foreign key, so one has to exist,
    and nothing about these tests depends on who it is. The display name lives
    on `profiles` rather than here and is not needed.
    """
    user = User(id=new_id(), email=f"{new_id().lower()}@example.com", password_hash="x")
    db.add(user)
    await db.flush()
    return user.id


class TestWhenAScanNeedsAModel:
    """The rule that decides whether a request costs money.

    A PDF whose pages are pictures of words has no text layer to parse, so
    `extract_text` returns nothing — and nothing is what it used to stay: the
    document was stored with "It may be a scan" and could never be asked
    anything. A photographed bill, a posted-in form, a prescription are all
    exactly this, and all exactly what somebody wants to ask about.

    The second attempt is the call that already reads images, handed the PDF
    with its own mime type: no rasterising and no OCR dependency.

    Both ways of getting this wrong are expensive. Never trying leaves the
    feature missing. Trying on every PDF doubles the cost of the common case,
    where the parser already succeeded — so these are stated exhaustively.
    """

    def test_a_pdf_with_text_is_not_sent_to_a_model(self) -> None:
        """The common case, and the one that has to stay cheap."""
        assert not needs_a_model("contract.pdf", "the notice period is thirty days", 1_000)

    def test_a_pdf_with_no_text_is(self) -> None:
        assert needs_a_model("bill.pdf", "", 1_000)

    @pytest.mark.parametrize("text", ["", "   ", "\n\n", "\t \n"])
    def test_whitespace_is_not_text(self, text: str) -> None:
        """A parser that returns a page of blank lines found nothing.

        Checking truthiness rather than content would read those as a document
        and leave the scan unread.
        """
        assert needs_a_model("bill.pdf", text, 1_000)

    @pytest.mark.parametrize(
        "filename",
        ["notes.txt", "book.xlsx", "deck.pptx", "letter.docx", "data.csv", "photo.jpg"],
    )
    def test_only_pdfs_get_a_second_attempt(self, filename: str) -> None:
        """Everything else either parsed or is beyond help.

        A corrupt .docx is corrupt, and an image never reaches here — it takes
        the vision route from the start. Offering a model pass for all of them
        would spend on files no model would read better.
        """
        assert not needs_a_model(filename, "", 1_000)

    def test_the_check_is_case_insensitive(self) -> None:
        """Windows and many mail clients hand over an upper-case extension."""
        assert needs_a_model("SCAN.PDF", "", 1_000)

    def test_a_scan_too_large_to_send_is_declined(self) -> None:
        """The model takes the PDF inline, so the whole file is one request.

        `MAX_BYTES` allows more than that, which leaves a window where the
        honest answer is the original one: stored, visible, and unanswerable.
        """
        assert not needs_a_model("huge.pdf", "", INLINE_READ_BYTES + 1)

    def test_a_scan_exactly_at_the_limit_is_attempted(self) -> None:
        """Off by one here declines a file that would have worked."""
        assert needs_a_model("big.pdf", "", INLINE_READ_BYTES)


@pytest.mark.integration
class TestReadingAScanEndToEnd:
    """One pass through `ingest`, to prove the predicate is actually wired.

    The rule itself is pinned above without a database. This is the other
    half — that the branch exists, hands over the PDF rather than an image
    type, and asks for a transcription rather than a summary.

    Takes the `client` fixture without making a request. That is for the
    database engine, not for HTTP: the engine is process-global and
    `init_engine` is a no-op once one exists, so it stays bound to whichever
    event loop built it. `client` wraps each test in a LifespanManager that
    creates and disposes it, which is how every other integration test here
    gets a working session.
    """

    async def test_a_scan_is_read_and_asked_to_transcribe(self, client: AsyncClient) -> None:
        llm = ReadingLlm(reads="INVOICE\n\nAmount due: 4,200")

        async with session_scope() as db:
            owner = await a_user(db)
            document = await DocumentService(db, llm).ingest(
                owner_id=owner, filename="bill.pdf", data=a_pdf(["", ""])
            )
            status = document.status
            extracted = document.extracted_text or ""

        assert llm.files_read == ["application/pdf"]
        assert status == "ready"
        assert "Amount due: 4,200" in extracted

        # The instruction matters as much as the call: this text becomes the
        # only record of the file, so a summary would lose the amount, the
        # date and the reference number — the things anybody asks a bill.
        instruction = llm.instructions[0]
        assert "Transcribe" in instruction
        assert "Do not summarise" in instruction
        # And it must not invent a reading of something it cannot make out,
        # which on a prescription is the difference that matters.
        assert "illegible" in instruction

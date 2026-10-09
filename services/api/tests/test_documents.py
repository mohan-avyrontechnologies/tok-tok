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

import pypdf
import pytest

from toktok.core.errors import ValidationError
from toktok.modules.documents.service import (
    CHUNK_CHARS,
    CHUNK_OVERLAP,
    DETAIL_KINDS,
    FACTS_SCHEMA,
    _clean_details,
    chunk,
    extract_text,
    image_mime,
    is_image,
)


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
        with pytest.raises(ValidationError, match="not readable as text"):
            extract_text("notes.txt", b"\xff\xfe\x00\x01 not utf-8")

    def test_an_unsupported_type_says_what_is_supported(self) -> None:
        # Images joined the list when they became readable by a vision
        # model, so the sentence somebody is shown had to grow with it.
        with pytest.raises(ValidationError, match="PDF, text, Markdown and image"):
            extract_text("spreadsheet.xlsx", b"PK\x03\x04")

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
            extract_text("spreadsheet.xlsx", b"not a spreadsheet either")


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

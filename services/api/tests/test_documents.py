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

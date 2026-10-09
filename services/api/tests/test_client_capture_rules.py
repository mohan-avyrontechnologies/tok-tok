"""The name the cameras give a photograph, checked against what reads it.

Both cameras name their capture from `packages/contracts/src/capture.ts`,
and the name is not cosmetic. `documents/service.py` decides an upload is a
photograph by its suffix:

    IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp")
    def is_image(filename): return filename.lower().endswith(IMAGE_SUFFIXES)

so a capture named without one is handed to the text extractor, which finds
nothing readable in a JPEG. The upload comes back as a document that could
not be read, and nothing in that message mentions the name. The photograph
was fine; it was addressed wrongly.

`image_mime` then maps the suffix to the content type the vision model is
told, **defaulting to image/png**. So a mismatch between the extension the
clients write and the type they encode is not an error either — it is a
JPEG quietly announced as a PNG.
"""

from __future__ import annotations

import re
from pathlib import Path

from toktok.modules.documents.service import IMAGE_SUFFIXES, image_mime, is_image

CAPTURE_TS = Path(__file__).resolve().parents[3] / "packages" / "contracts" / "src" / "capture.ts"


def _string_constant(name: str) -> str:
    """Read `export const <name> = '<value>';` out of the shared module."""
    source = CAPTURE_TS.read_text(encoding="utf-8")
    match = re.search(rf"export const {name}\s*=\s*['\"]([^'\"]+)['\"]\s*;", source)
    assert match is not None, f"{name} is not exported from {CAPTURE_TS.name}"
    return match.group(1)


class TestTheCapturedNameIsReadAsAnImage:
    def test_the_shared_module_exists(self) -> None:
        assert CAPTURE_TS.is_file(), f"expected {CAPTURE_TS}"

    def test_the_extension_is_one_this_server_recognises(self) -> None:
        assert _string_constant("CAPTURE_EXTENSION") in IMAGE_SUFFIXES

    def test_a_captured_name_passes_is_image(self) -> None:
        """The actual function, against the actual shape of the name.

        Worth running rather than reasoning about: `is_image` lower-cases
        before comparing, and the name carries a space and three dots.
        """
        extension = _string_constant("CAPTURE_EXTENSION")
        assert is_image(f"Photo 2026-10-10 14.05.03{extension}")

    def test_the_encoded_type_matches_what_the_suffix_implies(self) -> None:
        """Otherwise the vision model is told the wrong type and never knows.

        `image_mime` falls back to image/png for an unrecognised suffix, so
        this cannot fail loudly — it can only be wrong.
        """
        extension = _string_constant("CAPTURE_EXTENSION")
        assert image_mime(f"photo{extension}") == _string_constant("CAPTURE_MIME")

    def test_the_mime_is_also_one_the_upload_endpoint_accepts(self) -> None:
        """The two gates are different, and a capture has to pass both.

        `is_image` decides how the file is *read*; the media rules decide
        whether it is accepted at all. A type that cleared one and not the
        other would be refused before anything looked at the suffix.
        """
        from toktok.modules.media.rules import IMAGE_TYPES

        assert _string_constant("CAPTURE_MIME") in IMAGE_TYPES

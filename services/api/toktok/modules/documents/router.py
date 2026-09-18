"""Documents module — PDF and image extraction, OCR fallback, chunking, embeddings, and grounded
question answering.

Endpoints arrive in P7. The package exists now so the structure is
settled and each phase is a matter of filling in, not rearranging.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/documents", tags=["documents"])

"""Speech module — Transcription and synthesis behind one interface, with per-language engine
selection and confidence scores.

Endpoints arrive in P5. The package exists now so the structure is
settled and each phase is a matter of filling in, not rearranging.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/speech", tags=["speech"])

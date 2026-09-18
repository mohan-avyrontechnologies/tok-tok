"""Media module — Presigned uploads, type and size validation, virus scanning, image thumbnails,
audio transcoding.

Endpoints arrive in P4. The package exists now so the structure is
settled and each phase is a matter of filling in, not rearranging.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/media", tags=["media"])

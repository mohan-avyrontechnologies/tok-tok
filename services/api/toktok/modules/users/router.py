"""Users module — Profiles, avatars, display names and their phonetic variants, preferred language,
notification settings.

Endpoints arrive in P1. The package exists now so the structure is
settled and each phase is a matter of filling in, not rearranging.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/users", tags=["users"])

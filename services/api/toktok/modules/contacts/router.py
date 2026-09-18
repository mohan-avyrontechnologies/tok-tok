"""Contacts module — The address book that voice routing resolves against, including nicknames and
interaction frequency.

Endpoints arrive in P2. The package exists now so the structure is
settled and each phase is a matter of filling in, not rearranging.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/contacts", tags=["contacts"])

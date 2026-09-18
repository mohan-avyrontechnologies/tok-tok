"""Audit module — Append-only record of privileged actions and every AI-initiated send.

Endpoints arrive in P8. The package exists now so the structure is
settled and each phase is a matter of filling in, not rearranging.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/audit", tags=["audit"])

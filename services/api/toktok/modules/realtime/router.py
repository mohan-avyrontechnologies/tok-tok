"""Realtime module — HTTP surface around the socket gateway: connection tickets, presence
snapshots, room diagnostics.

Endpoints arrive in P2. The package exists now so the structure is
settled and each phase is a matter of filling in, not rearranging.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/realtime", tags=["realtime"])

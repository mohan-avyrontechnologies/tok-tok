"""Messages module — Send, edit, delete, reply, react. Owns per-conversation sequence numbers and
delivery receipts.

Endpoints arrive in P2. The package exists now so the structure is
settled and each phase is a matter of filling in, not rearranging.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/messages", tags=["messages"])

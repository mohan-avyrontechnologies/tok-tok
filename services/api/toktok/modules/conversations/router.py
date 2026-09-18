"""Conversations module — Direct and group threads, membership, roles, invites, mute and archive
state.

Endpoints arrive in P2. The package exists now so the structure is
settled and each phase is a matter of filling in, not rearranging.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/conversations", tags=["conversations"])

"""Ai Router module — The flagship. Turns a transcript into a validated intent, resolves
recipients, and hands off to the messages module.

Endpoints arrive in P5. The package exists now so the structure is
settled and each phase is a matter of filling in, not rearranging.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/ai", tags=["ai-router"])

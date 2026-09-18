"""Notifications module — Device token registry, push fan-out, in-app notification centre, quiet
hours.

Endpoints arrive in P8. The package exists now so the structure is
settled and each phase is a matter of filling in, not rearranging.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/notifications", tags=["notifications"])

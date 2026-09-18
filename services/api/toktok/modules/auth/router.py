"""Auth module — Registration, login, refresh rotation, password reset, optional phone OTP and
OAuth. Issues the tokens every client uses.

Endpoints arrive in P1. The package exists now so the structure is
settled and each phase is a matter of filling in, not rearranging.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/auth", tags=["auth"])

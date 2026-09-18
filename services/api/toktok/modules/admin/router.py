"""Admin module — User management, group oversight, content reports, usage dashboards. Super-admin
tenancy layers onto the same RBAC.

Endpoints arrive in P8. The package exists now so the structure is
settled and each phase is a matter of filling in, not rearranging.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/admin", tags=["admin"])

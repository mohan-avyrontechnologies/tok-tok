"""The /v1 router.

Every module hangs off this one router, so the versioned surface is visible
in a single file. Adding a module means one import and one include_router —
and it appears in the OpenAPI document, and therefore in the generated
TypeScript client, automatically.
"""

from __future__ import annotations

from fastapi import APIRouter

from toktok.modules.admin.router import router as admin_router
from toktok.modules.ai_router.router import router as ai_router
from toktok.modules.audit.router import router as audit_router
from toktok.modules.auth.router import router as auth_router
from toktok.modules.contacts.router import router as contacts_router
from toktok.modules.conversations.group_router import router as groups_router
from toktok.modules.conversations.router import router as conversations_router
from toktok.modules.documents.router import router as documents_router
from toktok.modules.ledger.router import router as ledger_router
from toktok.modules.location.router import router as location_router
from toktok.modules.media.router import router as media_router
from toktok.modules.messages.router import router as messages_router
from toktok.modules.notifications.router import router as notifications_router
from toktok.modules.obligations.router import router as obligations_router
from toktok.modules.places.router import router as places_router
from toktok.modules.realtime.router import router as realtime_router
from toktok.modules.recordings.router import router as recordings_router
from toktok.modules.reminders.router import router as reminders_router
from toktok.modules.speech.router import router as speech_router
from toktok.modules.users.router import router as users_router

api_v1 = APIRouter(prefix="/v1")

for module_router in (
    auth_router,
    users_router,
    contacts_router,
    conversations_router,
    groups_router,
    messages_router,
    realtime_router,
    media_router,
    speech_router,
    ai_router,
    location_router,
    places_router,
    reminders_router,
    obligations_router,
    ledger_router,
    documents_router,
    recordings_router,
    notifications_router,
    admin_router,
    audit_router,
):
    api_v1.include_router(module_router)

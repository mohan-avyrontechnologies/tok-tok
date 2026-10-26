"""Reminders module — understand, confirm, then create.

``/parse`` is the only endpoint that reads natural language, and it is the
only one that writes nothing. Everything that changes state takes explicit
fields, so the user's confirmation — and any edit they made on the
confirmation card — is what gets stored, rather than a re-reading of the
sentence they said a moment ago.

The voice path adds no endpoints at all: a client records, posts to the
existing ``/v1/ai/transcribe``, and sends the English transcript here. There
is one speech pipeline in this product and reminders do not get their own.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from toktok.api.deps import CurrentUserId, DbSession, SettingsDep, SioDep
from toktok.modules.reminders.schemas import (
    CreateReminderRequest,
    ParseReminderRequest,
    ReminderListResponse,
    ReminderOut,
    ReminderPreview,
    SnoozeReminderRequest,
    UpdateReminderRequest,
)
from toktok.modules.reminders.service import ReminderService
from toktok.providers.interfaces import LlmProvider
from toktok.providers.registry import get_llm_provider
from toktok.realtime.broadcast import broadcast_reminder_changed

router = APIRouter(prefix="/reminders", tags=["reminders"])

LlmDep = Annotated[LlmProvider, Depends(get_llm_provider)]


def _service(db: DbSession, settings: SettingsDep, llm: LlmDep) -> ReminderService:
    return ReminderService(db, settings, llm)


ServiceDep = Annotated[ReminderService, Depends(_service)]


@router.post(
    "/parse",
    response_model=ReminderPreview,
    status_code=status.HTTP_200_OK,
    summary="Work out what a reminder request means, without creating it",
)
async def parse_reminder(
    body: ParseReminderRequest, service: ServiceDep, user_id: CurrentUserId
) -> ReminderPreview:
    """Read the request and say what would happen.

    Nothing is written. The user sees the English title and the resolved time
    and agrees to it before a row exists — the same confirm-first shape voice
    routing uses for recipients, and for the same reason: a reminder at the
    wrong time is worse than no reminder.

    When the request names an existing reminder and more than one matches,
    the matches come back in ``matches`` with ``ambiguous`` set, and no
    action is taken. Picking the closest would be a silent guess about which
    of the user's reminders to change.
    """
    return await service.preview(user_id=user_id, text=body.text, timezone=body.timezone)


@router.get("", response_model=ReminderListResponse, summary="Your reminders")
async def list_reminders(
    service: ServiceDep,
    user_id: CurrentUserId,
    timezone: Annotated[str | None, Query(max_length=64)] = None,
    include_done: Annotated[bool, Query()] = False,
) -> ReminderListResponse:
    """Everything live, plus the same rows split by when they are due.

    The split is server-side because "today" is a fact about the user's zone,
    and two clients deciding it independently is two chances to disagree
    about which day a 11:30 PM reminder belongs to.

    `overdue` is separate from `today` so a reminder that rang last week and
    was never acknowledged stops being presented as though it were due this
    afternoon. It is still live and still actionable — snooze or complete
    both work on it — it is simply no longer pretending to be today.
    """
    live, overdue, today, upcoming = await service.split_buckets(user_id=user_id, timezone=timezone)
    rows = await service.list_for(user_id=user_id, include_done=True) if include_done else live
    return ReminderListResponse(
        reminders=[service.to_out(r) for r in rows],
        overdue=[service.to_out(r) for r in overdue],
        today=[service.to_out(r) for r in today],
        upcoming=[service.to_out(r) for r in upcoming],
    )


@router.get("/{reminder_id}", response_model=ReminderOut, summary="One reminder")
async def get_reminder(
    reminder_id: str, service: ServiceDep, user_id: CurrentUserId
) -> ReminderOut:
    return service.to_out(await service.load(reminder_id, user_id))


@router.post(
    "",
    response_model=ReminderOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a reminder the user has confirmed",
)
async def create_reminder(
    body: CreateReminderRequest,
    service: ServiceDep,
    sio: SioDep,
    user_id: CurrentUserId,
) -> ReminderOut:
    reminder = await service.create(
        user_id=user_id,
        title=body.title,
        due_at=body.due_at,
        timezone=body.timezone,
        recurrence=body.recurrence,
        reminder_type=body.type,
        source=body.source,
        source_transcript=body.source_transcript,
        language=body.language,
        place_id=body.place_id,
        trigger=body.trigger,
        heading_to=body.heading_to,
    )
    await service.record(reminder=reminder, action="created", source=body.source)
    out = service.to_out(reminder)
    # The user's other devices are showing a reminder list that is now stale.
    await broadcast_reminder_changed(
        sio, user_id=user_id, reminder_id=reminder.id, change="created"
    )
    return out


@router.patch("/{reminder_id}", response_model=ReminderOut, summary="Edit a reminder")
async def update_reminder(
    reminder_id: str,
    body: UpdateReminderRequest,
    service: ServiceDep,
    sio: SioDep,
    user_id: CurrentUserId,
) -> ReminderOut:
    reminder = await service.update(
        reminder_id=reminder_id,
        user_id=user_id,
        title=body.title,
        due_at=body.due_at,
        timezone=body.timezone,
        recurrence=body.recurrence,
        clear_recurrence=body.clear_recurrence,
    )
    await service.record(reminder=reminder, action="updated")
    out = service.to_out(reminder)
    await broadcast_reminder_changed(
        sio, user_id=user_id, reminder_id=reminder.id, change="updated"
    )
    return out


@router.post(
    "/{reminder_id}/snooze", response_model=ReminderOut, summary="Put a reminder off briefly"
)
async def snooze_reminder(
    reminder_id: str,
    body: SnoozeReminderRequest,
    service: ServiceDep,
    sio: SioDep,
    user_id: CurrentUserId,
) -> ReminderOut:
    reminder = await service.snooze(reminder_id=reminder_id, user_id=user_id, minutes=body.minutes)
    await service.record(reminder=reminder, action="snoozed", minutes=body.minutes)
    out = service.to_out(reminder)
    await broadcast_reminder_changed(
        sio, user_id=user_id, reminder_id=reminder.id, change="snoozed"
    )
    return out


@router.post(
    "/{reminder_id}/complete", response_model=ReminderOut, summary="Mark a reminder as done"
)
async def complete_reminder(
    reminder_id: str, service: ServiceDep, sio: SioDep, user_id: CurrentUserId
) -> ReminderOut:
    """Done with this one.

    For a repeating reminder this completes the *instance* and moves to the
    next occurrence — the series continues, because ending it is a different
    request and the user did not make it.
    """
    reminder = await service.complete(reminder_id=reminder_id, user_id=user_id)
    await service.record(reminder=reminder, action="completed")
    out = service.to_out(reminder)
    await broadcast_reminder_changed(
        sio, user_id=user_id, reminder_id=reminder.id, change="completed"
    )
    return out


@router.post(
    "/{reminder_id}/pause", response_model=ReminderOut, summary="Hold a repeating reminder"
)
async def pause_reminder(
    reminder_id: str, service: ServiceDep, sio: SioDep, user_id: CurrentUserId
) -> ReminderOut:
    reminder = await service.set_paused(reminder_id=reminder_id, user_id=user_id, paused=True)
    await service.record(reminder=reminder, action="paused")
    out = service.to_out(reminder)
    await broadcast_reminder_changed(sio, user_id=user_id, reminder_id=reminder.id, change="paused")
    return out


@router.post(
    "/{reminder_id}/resume", response_model=ReminderOut, summary="Start a held reminder again"
)
async def resume_reminder(
    reminder_id: str, service: ServiceDep, sio: SioDep, user_id: CurrentUserId
) -> ReminderOut:
    reminder = await service.set_paused(reminder_id=reminder_id, user_id=user_id, paused=False)
    await service.record(reminder=reminder, action="resumed")
    out = service.to_out(reminder)
    await broadcast_reminder_changed(
        sio, user_id=user_id, reminder_id=reminder.id, change="resumed"
    )
    return out


@router.post(
    "/{reminder_id}/delete",
    response_model=ReminderOut,
    summary="Take it off the list",
)
async def delete_reminder(
    reminder_id: str, service: ServiceDep, sio: SioDep, user_id: CurrentUserId
) -> ReminderOut:
    """Gone from every view, and never fires again.

    Distinct from the cancel below, which keeps it visible under Done —
    somebody who called a reminder off usually still wants to see that they
    did. This is the other thing.

    `POST .../delete` for symmetry with the obligation version; see the note
    there about why the method does not match the noun.
    """
    reminder = await service.delete(reminder_id=reminder_id, user_id=user_id)
    # `to_out`, like every other endpoint here, and built before the
    # broadcast. `ReminderOut` carries three fields the row does not have —
    # `recurrence`, `due_label`, `snoozed` — so validating the model directly
    # off the ORM object raises, and raising *after* the delete committed is
    # the worst shape available: the work is done and the caller sees a 500.
    out = service.to_out(reminder)
    await broadcast_reminder_changed(
        sio, user_id=user_id, reminder_id=reminder.id, change="deleted"
    )
    return out


@router.delete(
    "/{reminder_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Cancel a reminder",
)
async def cancel_reminder(
    reminder_id: str, service: ServiceDep, sio: SioDep, user_id: CurrentUserId
) -> None:
    """Cancelled, not deleted.

    The row stays so the audit trail still resolves — "why did this stop
    firing" is answerable, and a cancelled reminder can be told apart from
    one that never existed.
    """
    reminder = await service.cancel(reminder_id=reminder_id, user_id=user_id)
    await service.record(reminder=reminder, action="cancelled")
    await broadcast_reminder_changed(
        sio, user_id=user_id, reminder_id=reminder.id, change="cancelled"
    )

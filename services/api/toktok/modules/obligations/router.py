"""Obligations module — two questions, and four ways to correct an answer.

The listing takes a `role` rather than offering a view per state, because
there are only two questions a person actually has: what do I owe, and what
am I owed. The second one is the one the old reminder model could not express
at all — a reminder belongs to one person and has no assigner, so "has B
started the thing I asked for" had nowhere to be answered.

Every write here is a person overruling the model. That is deliberate: a
system that reads intent out of chat will sometimes be wrong, and the repair
has to be one tap rather than a support conversation. Which is why `complete`
is open to either party — the person waiting often learns it is done before
the person who did it gets round to saying so.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from toktok.api.deps import CurrentUserId, DbSession
from toktok.modules.obligations.schemas import (
    ObligationEventOut,
    ObligationListResponse,
    ObligationOut,
    ReassignRequest,
    SnoozeRequest,
)
from toktok.modules.obligations.service import ObligationService

router = APIRouter(prefix="/obligations", tags=["obligations"])


def _service(db: DbSession) -> ObligationService:
    return ObligationService(db)


ServiceDep = Annotated[ObligationService, Depends(_service)]


def _out(obligation: object) -> ObligationOut:
    return ObligationOut.model_validate(obligation, from_attributes=True)


@router.get("", response_model=ObligationListResponse, summary="What you owe, or are owed")
async def list_obligations(
    service: ServiceDep,
    user_id: CurrentUserId,
    role: Annotated[str, Query(pattern="^(mine|theirs|all)$")] = "mine",
    state: Annotated[list[str] | None, Query()] = None,
) -> ObligationListResponse:
    """`role=mine` is work you are on the hook for; `role=theirs` is work you
    are waiting on somebody else for.

    Unfiltered by state on purpose — a client showing "completed last week"
    next to "overdue" is a reasonable screen, and deciding that for them here
    would mean another query parameter to undo it.
    """
    rows = await service.list_for(user_id=user_id, role=role, states=state)
    return ObligationListResponse(obligations=[_out(row) for row in rows])


@router.get(
    "/{obligation_id}",
    response_model=ObligationOut,
    summary="One obligation, with its history",
)
async def get_obligation(
    obligation_id: str, service: ServiceDep, user_id: CurrentUserId
) -> ObligationOut:
    """The detail view carries the event log.

    "Why am I being reminded about this" has to be answerable, and the answer
    is the quoted sentence that created it plus every move since.
    """
    obligation = await service.for_user(user_id=user_id, obligation_id=obligation_id)
    out = _out(obligation)
    out.events = [
        ObligationEventOut.model_validate(event, from_attributes=True)
        for event in await service.events_for(obligation_id)
    ]
    return out


@router.post("/{obligation_id}/complete", response_model=ObligationOut, summary="It is done")
async def complete_obligation(
    obligation_id: str, service: ServiceDep, user_id: CurrentUserId
) -> ObligationOut:
    """Either party may say so, and the log records which one did."""
    return _out(await service.complete(user_id=user_id, obligation_id=obligation_id))


@router.post("/{obligation_id}/cancel", response_model=ObligationOut, summary="Never mind this one")
async def cancel_obligation(
    obligation_id: str, service: ServiceDep, user_id: CurrentUserId
) -> ObligationOut:
    """Dropped rather than finished — the distinction survives in the state,
    so a cancelled task is never counted as work delivered."""
    return _out(await service.cancel(user_id=user_id, obligation_id=obligation_id))


@router.post("/{obligation_id}/snooze", response_model=ObligationOut, summary="Not right now")
async def snooze_obligation(
    obligation_id: str, body: SnoozeRequest, service: ServiceDep, user_id: CurrentUserId
) -> ObligationOut:
    """Moves the next reminder and nothing else.

    The obligation is unchanged and still owed; somebody simply cannot deal
    with it this minute. Silencing it by marking it done would lose the task.
    """
    return _out(
        await service.snooze(user_id=user_id, obligation_id=obligation_id, minutes=body.minutes)
    )


@router.post(
    "/{obligation_id}/reassign",
    response_model=ObligationOut,
    summary="Somebody else is doing it",
)
async def reassign_obligation(
    obligation_id: str, body: ReassignRequest, service: ServiceDep, user_id: CurrentUserId
) -> ObligationOut:
    """Closes this one and opens a fresh obligation for the new owner.

    Returns the new one, since that is what the caller now cares about.
    Rewriting `owner_id` in place would have been less code and would have
    quietly erased the fact that the first person was asked, and nudged.
    """
    return _out(
        await service.reassign(
            user_id=user_id, obligation_id=obligation_id, new_owner_id=body.owner_id
        )
    )

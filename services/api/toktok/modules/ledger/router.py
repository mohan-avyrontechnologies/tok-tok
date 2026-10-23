"""The ledger: who owes whom.

One person's private note. Nothing here notifies the counterparty or appears
on their side — see the migration `a7d35e81b602` for why that one-sidedness is
a design decision rather than a missing feature.

Every endpoint returns the whole entry rather than a status, for the reason
the rest of this API does: the screen that just acted is the screen that has
to show the result, and a client that has to re-fetch to find out what
happened will sometimes show the old number.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status

from toktok.api.deps import CurrentUserId, DbSession
from toktok.modules.ledger.schemas import (
    CreateEntryRequest,
    EntryResponse,
    LedgerResponse,
    PayRequest,
    UpdateEntryRequest,
)
from toktok.modules.ledger.service import LedgerService

router = APIRouter(prefix="/ledger", tags=["ledger"])


def _service(db: DbSession) -> LedgerService:
    return LedgerService(db)


ServiceDep = Annotated[LedgerService, Depends(_service)]


async def _out(service: LedgerService, entry_id: str, user_id: str) -> EntryResponse:
    entry = await service.owned(user_id=user_id, entry_id=entry_id)
    payments = (await service.payments_for([entry.id])).get(entry.id, [])
    return EntryResponse(entry=service.to_out(entry, payments=payments))


@router.get("", response_model=LedgerResponse, summary="Who owes whom")
async def read_ledger(service: ServiceDep, user_id: CurrentUserId) -> LedgerResponse:
    """Balances and entries in one request.

    Both at once because the screen shows both, and a ledger is small: a
    person with fifty open debts has a bookkeeping problem rather than a
    paging problem. The balances are computed here rather than on the device
    because netting is arithmetic on money and the phrasing of a negative
    balance — "you owe Hari" versus "Hari owes you" — is the one thing about
    it that is easy to get backwards.
    """
    open_entries, closed_entries = await service.entries_for(user_id=user_id)
    payments = await service.payments_for([entry.id for entry in open_entries + closed_entries])
    shown = [service.to_out(entry, payments=payments.get(entry.id, [])) for entry in open_entries]
    return LedgerResponse(
        balances=service.balances(shown),
        entries=shown,
        closed=[
            service.to_out(entry, payments=payments.get(entry.id, [])) for entry in closed_entries
        ],
    )


@router.post(
    "",
    response_model=EntryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Write one down",
)
async def create_entry(
    body: CreateEntryRequest, service: ServiceDep, user_id: CurrentUserId
) -> EntryResponse:
    """By hand, for everything the product did not hear.

    Not marked automatic, which is what keeps Undo off it: this person typed
    it, and the word for reversing their own typing is delete.
    """
    entry = await service.create(
        owner_id=user_id,
        direction=body.direction,
        amount=body.amount,
        currency=body.currency,
        counterparty_id=body.counterparty_id,
        counterparty_name=body.counterparty_name,
        note=body.note,
        due_at=body.due_at,
        due_text=body.due_text,
        source_kind="manual",
    )
    # `create` only returns None for a duplicate source, and a manual entry
    # has no source — so this cannot be None here, and asserting it is
    # clearer than a cast that hides the reasoning.
    assert entry is not None
    return await _out(service, entry.id, user_id)


@router.patch("/{entry_id}", response_model=EntryResponse, summary="Correct one")
async def update_entry(
    entry_id: str,
    body: UpdateEntryRequest,
    service: ServiceDep,
    user_id: CurrentUserId,
) -> EntryResponse:
    await service.update(
        user_id=user_id, entry_id=entry_id, fields=body.model_dump(exclude_unset=True)
    )
    return await _out(service, entry_id, user_id)


@router.post("/{entry_id}/pay", response_model=EntryResponse, summary="Money moved")
async def pay_entry(
    entry_id: str,
    service: ServiceDep,
    user_id: CurrentUserId,
    body: PayRequest | None = None,
) -> EntryResponse:
    """A payment, or the whole thing.

    One endpoint for "Settle" and for "they gave me five hundred of it",
    because settling in full is a payment that happens to cover everything.
    Two endpoints would be two places that decide when an entry closes.

    The body is optional so that Settle is a tap with nothing attached — the
    lesson from `confirm`, which promised that in its docstring and required a
    body for months.
    """
    await service.pay(
        user_id=user_id,
        entry_id=entry_id,
        amount=body.amount if body else None,
        paid_at=body.paid_at if body else None,
        note=body.note if body else None,
    )
    return await _out(service, entry_id, user_id)


@router.post("/{entry_id}/reopen", response_model=EntryResponse, summary="Not settled after all")
async def reopen_entry(entry_id: str, service: ServiceDep, user_id: CurrentUserId) -> EntryResponse:
    """Undo a settlement, keeping the payments.

    The payments are facts about money that moved; the state is a summary of
    them. Reopening must not throw the facts away.
    """
    await service.reopen(user_id=user_id, entry_id=entry_id)
    return await _out(service, entry_id, user_id)


@router.post("/{entry_id}/undo", response_model=EntryResponse, summary="I did not agree to that")
async def undo_entry(entry_id: str, service: ServiceDep, user_id: CurrentUserId) -> EntryResponse:
    """Remove a debt the product recorded on its own.

    This is the half that makes automatic money entries defensible. The
    notification that announced the entry is the confirmation — "Noted: Hari
    owes you ₹2,000 · tap to undo" — and this is what the tap reaches.

    Marks it `void` rather than deleting, so a retried job cannot recreate the
    entry somebody has just dismissed, and so "what did the assistant get
    wrong" stays countable.
    """
    await service.undo(user_id=user_id, entry_id=entry_id)
    return await _out(service, entry_id, user_id)


@router.delete("/{entry_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete one")
async def delete_entry(entry_id: str, service: ServiceDep, user_id: CurrentUserId) -> None:
    await service.delete(user_id=user_id, entry_id=entry_id)

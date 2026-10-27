"""Keeping the ledger.

One person's private note of who owes whom. Everything here is written for a
table that is small — tens of rows, not thousands — and that assumption buys a
lot of simplicity: outstanding amounts are summed from the payments rather
than cached on the entry, so there is exactly one source of truth about how
much is left and no possibility of drift between a running total and the
payments that produced it.

The one thing this service is strict about is refusing to invent money. An
amount it cannot parse, a currency it has never been tested with, a direction
it does not recognise: each produces an error rather than a row. Money is the
domain where a wrong row is worse than a missing one, and every default here
is set accordingly.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.core import autonomy, money
from toktok.core.errors import NotFoundError, ValidationError
from toktok.core.ids import new_id
from toktok.db.models import LedgerEntry, LedgerPayment, Profile
from toktok.logging import get_logger
from toktok.modules.contacts.naming import PeopleNaming
from toktok.modules.ledger.schemas import Balance, EntryOut, PaymentOut

log = get_logger(__name__)

#: How many closed entries the tab carries. A ledger keeps its history for the
#: audit trail; the screen only has to answer "what happened lately".
CLOSED_LIMIT = 50

#: Nobody, named. Used when an entry has no counterparty id and no text, which
#: the API refuses to create but an older row might hold.
UNKNOWN_PARTY = "Someone"


class LedgerService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # -- writing ----------------------------------------------------------

    async def create(
        self,
        *,
        owner_id: str,
        direction: str,
        amount: object,
        currency: object = "INR",
        counterparty_id: str | None = None,
        counterparty_name: str | None = None,
        note: str | None = None,
        due_at: dt.datetime | None = None,
        due_text: str | None = None,
        source_kind: str = "manual",
        source_id: str | None = None,
        evidence: str | None = None,
        confidence: float = 0.0,
        auto: bool = False,
        now: dt.datetime | None = None,
    ) -> LedgerEntry | None:
        """One entry, or `None` if this source already produced one.

        The duplicate check is by `(owner, source_kind, source_id)` and it
        matters more here than anywhere else in the product: a retried worker
        job is an ordinary event, and a ledger that doubles a debt because a
        queue redelivered is a ledger nobody can use. Unlike the obligation
        version it deliberately does *not* include the amount or the text —
        one sentence produces one entry, and a second reading of the same
        sentence that parsed the number differently must not produce a second
        row.

        Raises rather than guessing on anything it cannot read. See the module
        docstring.
        """
        now = now or dt.datetime.now(dt.UTC)

        which = money.direction_of(direction)
        if which is None:
            raise ValidationError("Say whether they owe you or you owe them.")

        parsed = money.parse_amount(amount, currency=currency) or (
            money.parse_amount(f"{amount} {currency}")
        )
        if parsed is None:
            raise ValidationError("That amount could not be read.")

        name = (counterparty_name or "").strip()[:120] or None
        if counterparty_id is None and not name:
            raise ValidationError("Say who the money is with.")
        if counterparty_id and not name:
            # Snapshotted, like the recording's speaker map and for the same
            # reason: the row has to keep reading after an account is deleted.
            name = await self.db.scalar(
                select(Profile.display_name).where(Profile.user_id == counterparty_id)
            )

        if source_id is not None:
            existing = await self.db.scalar(
                select(LedgerEntry).where(
                    LedgerEntry.owner_id == owner_id,
                    LedgerEntry.source_kind == source_kind,
                    LedgerEntry.source_id == source_id,
                )
            )
            if existing is not None:
                return None

        entry = LedgerEntry(
            id=new_id(),
            owner_id=owner_id,
            counterparty_id=counterparty_id,
            counterparty_text=name,
            direction=which,
            amount_minor=parsed.minor,
            currency=parsed.currency,
            state="open",
            note=(note or "").strip()[:2000] or None,
            due_at=due_at,
            due_text=(due_text or "").strip()[:200] or None,
            source_kind=source_kind,
            source_id=source_id,
            evidence=(evidence or "").strip()[:2000] or None,
            confidence=confidence,
            # A suggestion has no meaning here: an entry either exists or it
            # does not, and the confirmation is the notification. See
            # `core/autonomy.py::acts_on_money`.
            auto_created_at=now if auto else None,
        )
        self.db.add(entry)
        await self.db.flush()
        log.info(
            "ledger.created",
            entry_id=entry.id,
            direction=which,
            currency=parsed.currency,
            source=source_kind,
            auto=auto,
        )
        return entry

    async def update(
        self, *, user_id: str, entry_id: str, fields: dict[str, object]
    ) -> LedgerEntry:
        """Correct what was recorded.

        Refuses a settled or voided entry: both are decisions, and editing the
        amount of a debt somebody has already paid would make the payments
        add up to something other than the debt.
        """
        entry = await self.owned(user_id=user_id, entry_id=entry_id)
        if entry.state != "open":
            raise ValidationError("That one is closed. Reopen it first if it was wrong.")

        if "direction" in fields:
            which = money.direction_of(fields["direction"])
            if which is None:
                raise ValidationError("Say whether they owe you or you owe them.")
            entry.direction = which

        if "amount" in fields or "currency" in fields:
            # When only the currency changed, the amount is re-read from the
            # stored minor units — through `Decimal`, because dividing an int
            # by 100 in Python gives a float and this module's whole premise
            # is that money never touches one.
            currency = fields.get("currency", entry.currency)
            amount = fields.get("amount") or (
                Decimal(entry.amount_minor) / (money.minor_units(entry.currency) or 100)
            )
            parsed = money.parse_amount(amount, currency=currency)
            if parsed is None:
                raise ValidationError("That amount could not be read.")
            paid = await self.paid_minor(entry.id)
            if parsed.minor < paid:
                # Otherwise the payments would exceed the debt, and the
                # outstanding amount would go negative — which has no meaning
                # and would be displayed as money owed the other way.
                raise ValidationError(
                    f"{money.format_amount(paid, parsed.currency)} has already been paid "
                    "against this one."
                )
            entry.amount_minor = parsed.minor
            entry.currency = parsed.currency

        for field in ("note", "due_text"):
            if field in fields:
                text = str(fields[field] or "").strip()
                setattr(entry, field, text or None)
        if "counterparty_id" in fields:
            chosen = str(fields["counterparty_id"] or "") or None
            if chosen is not None:
                # Re-derived, never trusted. Otherwise this is an endpoint
                # that attaches a debt to any account in the organisation on
                # request — a worse hole than the guessing it exists to
                # replace, and in the one domain where a wrong row costs the
                # most.
                meant = await PeopleNaming(self.db).settle_for(
                    entry.counterparty_text or "", asked_by=user_id
                )
                if chosen not in {one.candidate.target_id for one in meant.shortlist}:
                    raise ValidationError("That is not one of the people this could be.")
            entry.counterparty_id = chosen
        if "counterparty_name" in fields:
            name = str(fields["counterparty_name"] or "").strip()[:120]
            if not name and entry.counterparty_id is None:
                raise ValidationError("Say who the money is with.")
            entry.counterparty_text = name or entry.counterparty_text
        if "due_at" in fields:
            entry.due_at = fields["due_at"]  # type: ignore[assignment]

        await self.db.flush()
        return entry

    async def pay(
        self,
        *,
        user_id: str,
        entry_id: str,
        amount: object = None,
        paid_at: dt.datetime | None = None,
        note: str | None = None,
    ) -> LedgerEntry:
        """Record money that moved.

        `amount` absent means the whole outstanding balance, which is what
        "Settle" does — so settling in full is a part payment that happens to
        cover everything, and there is one path rather than two that have to
        agree about when an entry closes.

        A payment larger than what is outstanding is refused rather than
        clamped. Somebody who types 5,000 against a ₹500 debt has made a
        mistake, and silently recording 500 would hide it; the ones who really
        were paid extra have a second entry pointing the other way, which is
        what actually happened.
        """
        entry = await self.owned(user_id=user_id, entry_id=entry_id)
        if entry.state == "void":
            raise ValidationError("That one was removed.")

        outstanding = entry.amount_minor - await self.paid_minor(entry.id)
        if outstanding <= 0:
            raise ValidationError("That one is already settled.")

        if amount is None:
            minor = outstanding
        else:
            parsed = money.parse_amount(amount, currency=entry.currency)
            if parsed is None:
                raise ValidationError("That amount could not be read.")
            if parsed.currency != entry.currency:
                raise ValidationError(
                    f"This one is in {entry.currency}. Record a separate entry for other "
                    "currencies."
                )
            minor = parsed.minor
            if minor > outstanding:
                raise ValidationError(
                    "That is more than is outstanding "
                    f"({money.format_amount(outstanding, entry.currency)})."
                )

        now = dt.datetime.now(dt.UTC)
        self.db.add(
            LedgerPayment(
                id=new_id(),
                entry_id=entry.id,
                amount_minor=minor,
                paid_at=paid_at or now,
                note=(note or "").strip()[:200] or None,
            )
        )
        await self.db.flush()

        if minor >= outstanding:
            entry.state = "settled"
            entry.settled_at = now
        await self.db.flush()
        log.info("ledger.paid", entry_id=entry.id, settled=entry.state == "settled")
        return entry

    async def reopen(self, *, user_id: str, entry_id: str) -> LedgerEntry:
        """Undo a settlement, keeping the payments.

        Somebody taps Settle on the wrong row often enough that this has to
        exist, and it must not delete the payments — those are facts about
        money that moved, and the state is only a summary of them.
        """
        entry = await self.owned(user_id=user_id, entry_id=entry_id)
        if entry.state == "open":
            return entry
        entry.state = "open"
        entry.settled_at = None
        await self.db.flush()
        return entry

    async def undo(self, *, user_id: str, entry_id: str) -> LedgerEntry:
        """Remove a debt nobody asked for.

        `void` and not deleted: the row stays so the dedupe guard still holds
        — otherwise the same sentence, read again by a retried job, would
        recreate the entry the person had just dismissed — and so that "what
        did the assistant get wrong" remains a number somebody can look up.

        Refused once money has moved against it, or once the person has
        settled it. See `core/autonomy.py::can_undo_money`.
        """
        entry = await self.owned(user_id=user_id, entry_id=entry_id)
        if not autonomy.can_undo_money(
            auto_created=entry.auto_created_at is not None,
            state=entry.state,
            payments=await self.payment_count(entry.id),
        ):
            raise ValidationError("This one is no longer new — delete it instead.")
        entry.state = "void"
        await self.db.flush()
        log.info("ledger.undone", entry_id=entry.id)
        return entry

    async def delete(self, *, user_id: str, entry_id: str) -> None:
        """Gone from every view.

        Soft, like reminders and tasks: the row is kept so the dedupe guard
        holds and the history stays answerable. `deleted_at` rather than
        `state`, because "I deleted this" and "this was never real" are
        different statements and somebody may want to know which they made.
        """
        entry = await self.owned(user_id=user_id, entry_id=entry_id)
        entry.deleted_at = dt.datetime.now(dt.UTC)
        await self.db.flush()

    # -- reading ----------------------------------------------------------

    async def owned(self, *, user_id: str, entry_id: str) -> LedgerEntry:
        entry = await self.db.get(LedgerEntry, entry_id)
        # 404 rather than 403 even for somebody else's row: confirming that an
        # entry with this id exists is itself a leak, the rule the rest of the
        # product follows.
        if entry is None or entry.owner_id != user_id or entry.deleted_at is not None:
            raise NotFoundError("That entry no longer exists.")
        return entry

    async def paid_minor(self, entry_id: str) -> int:
        rows = await self.db.scalars(
            select(LedgerPayment.amount_minor).where(LedgerPayment.entry_id == entry_id)
        )
        return sum(rows)

    async def payment_count(self, entry_id: str) -> int:
        rows = await self.db.scalars(
            select(LedgerPayment.id).where(LedgerPayment.entry_id == entry_id)
        )
        return len(list(rows))

    async def payments_for(self, entry_ids: list[str]) -> dict[str, list[LedgerPayment]]:
        """Every payment against these entries, in one query."""
        if not entry_ids:
            return {}
        rows = await self.db.scalars(
            select(LedgerPayment)
            .where(LedgerPayment.entry_id.in_(entry_ids))
            .order_by(LedgerPayment.paid_at)
        )
        found: dict[str, list[LedgerPayment]] = {}
        for payment in rows:
            found.setdefault(payment.entry_id, []).append(payment)
        return found

    async def entries_for(self, *, user_id: str) -> tuple[list[LedgerEntry], list[LedgerEntry]]:
        """Open entries and recently closed ones, newest first."""
        rows = list(
            await self.db.scalars(
                select(LedgerEntry)
                .where(LedgerEntry.owner_id == user_id, LedgerEntry.deleted_at.is_(None))
                .order_by(LedgerEntry.created_at.desc())
            )
        )
        return (
            [entry for entry in rows if entry.state == "open"],
            [entry for entry in rows if entry.state != "open"][:CLOSED_LIMIT],
        )

    def to_out(
        self, entry: LedgerEntry, *, payments: list[LedgerPayment] | None = None
    ) -> EntryOut:
        paid = sum(payment.amount_minor for payment in payments or [])
        outstanding = max(0, entry.amount_minor - paid)
        return EntryOut(
            id=entry.id,
            direction=entry.direction,
            counterparty_id=entry.counterparty_id,
            counterparty_name=entry.counterparty_text or UNKNOWN_PARTY,
            amount_minor=entry.amount_minor,
            currency=entry.currency,
            amount=money.format_amount(entry.amount_minor, entry.currency),
            outstanding_minor=outstanding,
            outstanding=money.format_amount(outstanding, entry.currency),
            paid_minor=paid,
            state=entry.state,
            note=entry.note,
            due_at=entry.due_at,
            due_text=entry.due_text,
            source_kind=entry.source_kind,
            source_id=entry.source_id,
            evidence=entry.evidence,
            confidence=entry.confidence,
            auto=entry.auto_created_at is not None,
            undoable=autonomy.can_undo_money(
                auto_created=entry.auto_created_at is not None,
                state=entry.state,
                payments=len(payments or []),
            ),
            payments=[
                PaymentOut(
                    id=payment.id,
                    amount_minor=payment.amount_minor,
                    amount=money.format_amount(payment.amount_minor, entry.currency),
                    paid_at=payment.paid_at,
                    note=payment.note,
                )
                for payment in payments or []
            ],
            created_at=entry.created_at,
            settled_at=entry.settled_at,
        )

    def balances(self, entries: list[EntryOut]) -> list[Balance]:
        """What each person and the reader owe each other, per currency.

        Netted within a currency — "you owe me 500 and I owe you 200" is one
        fact about one relationship, and two rows would make the reader do the
        subtraction. Never netted across currencies: there is no exchange rate
        in this product and inventing one would make the ledger wrong by
        however far the rate has moved.

        Keyed on the counterparty's id when they have one and on their name
        when they do not, so two unrelated people called Hari do not merge
        and one person does not split in two because half their entries
        predate them joining.
        """
        totals: dict[tuple[str, str], Balance] = {}
        for entry in entries:
            if entry.state != "open":
                continue
            key = (entry.counterparty_id or f"name:{entry.counterparty_name}", entry.currency)
            running = totals.get(key)
            if running is None:
                running = Balance(
                    counterparty_id=entry.counterparty_id,
                    counterparty_name=entry.counterparty_name,
                    currency=entry.currency,
                    net_minor=0,
                    summary="",
                    entries=0,
                )
                totals[key] = running
            sign = 1 if entry.direction == money.OWED_TO_ME else -1
            running.net_minor += sign * entry.outstanding_minor
            running.entries += 1

        settled: list[Balance] = []
        for running in totals.values():
            running.summary = _summary(running)
            # A relationship that nets to nothing is not shown. It is also not
            # an error: "you owe me 500, I owe you 500" is a real and common
            # state, and the honest display of it is nothing at all.
            if running.net_minor:
                settled.append(running)
        # Largest first, in both directions: the biggest numbers are what
        # somebody opens this screen to look at.
        return sorted(settled, key=lambda balance: -abs(balance.net_minor))


def _summary(balance: Balance) -> str:
    """ "Hari owes you ₹300", or "You owe Hari ₹300".

    Phrased by the server so that no client has to decide how to word a
    negative number, which is the one thing about a balance that is easy to
    get backwards.
    """
    shown = money.format_amount(abs(balance.net_minor), balance.currency)
    if balance.net_minor > 0:
        return f"{balance.counterparty_name} owes you {shown}"
    if balance.net_minor < 0:
        return f"You owe {balance.counterparty_name} {shown}"
    return f"Settled up with {balance.counterparty_name}"

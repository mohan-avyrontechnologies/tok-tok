"""What the ledger looks like on the wire.

Two decisions run through all of it.

**Amounts travel twice**: as an integer of minor units, which is what
arithmetic is done on, and as a formatted string, which is what a person
reads. The server formats because the grouping is a judgement — ₹1,00,000 is
grouped the Indian way and $100,000 is not — and two clients formatting
independently is two chances to show somebody a number they have to count the
digits of.

**Balances are per currency, never netted across them.** Somebody owed ₹2,000
by a cousin and $50 by a colleague has two balances. There is no exchange rate
here and there must not be one: a ledger that invents a conversion is a ledger
that is wrong by whatever the rate moved.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from toktok.core.ids import ID_LENGTH

#: Which way a debt points, from the reader's side. See `core/money.py` for
#: why this is two words and not a sign.
Direction = Literal["owed_to_me", "owed_by_me"]
EntryState = Literal["open", "settled", "void"]


class PaymentOut(BaseModel):
    id: str
    amount_minor: int
    amount: str
    paid_at: dt.datetime
    note: str | None = None


class EntryOut(BaseModel):
    id: str
    direction: Direction
    #: Who the other party is. The id when they have an account, the name in
    #: both cases — a counterparty with no account is the normal case for a
    #: landlord or a shopkeeper, and the row still has to read.
    counterparty_id: str | None = None
    counterparty_name: str

    amount_minor: int
    currency: str
    #: The whole debt, formatted: "₹2,000".
    amount: str
    #: What is still outstanding after any payments, formatted and raw. Equal
    #: to the amount until somebody pays something.
    outstanding_minor: int
    outstanding: str
    paid_minor: int

    state: EntryState
    note: str | None = None
    due_at: dt.datetime | None = None
    due_text: str | None = None

    #: Where it came from and the sentence it was read out of. On the row
    #: because "why does my ledger think this" is the first question anybody
    #: asks about money, and the answer is a quote.
    source_kind: str
    source_id: str | None = None
    evidence: str | None = None
    confidence: float = 0.0

    #: Whether this appeared because a model was confident rather than because
    #: somebody wrote it, and whether one tap still reverses it. Both decided
    #: by the server, for the reason the task views give: two clients working
    #: it out is two chances to show a button that fails.
    auto: bool = False
    undoable: bool = False

    payments: list[PaymentOut] = []
    created_at: dt.datetime
    settled_at: dt.datetime | None = None


class Balance(BaseModel):
    """What one person and the reader owe each other, in one currency.

    Netted within a currency, because "you owe me 500 and I owe you 200" is
    one fact about one relationship and showing it as two rows makes the
    reader do the subtraction. Never netted *across* currencies — see the
    module docstring.
    """

    counterparty_id: str | None = None
    counterparty_name: str
    currency: str
    #: Positive when they owe the reader, negative when the reader owes them.
    #: A signed number here and not a direction, because this one *is*
    #: arithmetic: it is the result of a subtraction and the sign is its
    #: answer.
    net_minor: int
    #: The same thing as words, so no client has to decide how to phrase a
    #: negative balance: "Hari owes you ₹300" or "You owe Hari ₹300".
    summary: str
    #: How many open entries are behind it, for the tap-through.
    entries: int


class LedgerResponse(BaseModel):
    """The tab, in one request.

    Balances and entries together rather than two endpoints, because the
    screen shows both at once and a ledger is small — a person with fifty open
    debts has a bookkeeping problem, not a paging problem.
    """

    balances: list[Balance]
    entries: list[EntryOut]
    #: Everything settled or voided recently, for the "what happened" half of
    #: the screen. Capped server-side.
    closed: list[EntryOut] = []


class CreateEntryRequest(BaseModel):
    """Writing one down by hand.

    `amount` is a string on purpose. A float would be read out of JSON as a
    float, and 20.15 is not 20.15 in binary — the one place this product must
    not lose a paise is the one a person typed.
    """

    model_config = ConfigDict(extra="forbid")

    direction: Direction
    amount: Annotated[str, Field(min_length=1, max_length=32)]
    currency: Annotated[str, Field(min_length=3, max_length=8)] = "INR"
    counterparty_id: Annotated[str, Field(max_length=ID_LENGTH)] | None = None
    #: Required when there is no `counterparty_id`: a debt with nobody on the
    #: other side of it is not a debt anybody can act on.
    counterparty_name: Annotated[str, Field(max_length=120)] | None = None
    note: Annotated[str, Field(max_length=2000)] | None = None
    due_at: dt.datetime | None = None
    due_text: Annotated[str, Field(max_length=200)] | None = None


class UpdateEntryRequest(BaseModel):
    """Correcting one. Every field optional, so fixing the amount cannot blank
    the note."""

    model_config = ConfigDict(extra="forbid")

    direction: Direction | None = None
    amount: Annotated[str, Field(min_length=1, max_length=32)] | None = None
    currency: Annotated[str, Field(min_length=3, max_length=8)] | None = None
    counterparty_name: Annotated[str, Field(max_length=120)] | None = None
    #: Which account this entry is with, when a name has been settled to one.
    #:
    #: The one way to link an entry the product deliberately left unlinked. A
    #: name that matched two people — two Haris — is written down with the
    #: words and no account, because a ledger entry linked to the wrong
    #: person is the worst thing a shared name can spoil: it nets into a
    #: balance, and a balance quietly says somebody owes money they do not.
    #:
    #: Validated against who the name could plausibly have meant, not
    #: accepted on trust. See the service.
    counterparty_id: str | None = None
    note: Annotated[str, Field(max_length=2000)] | None = None
    due_at: dt.datetime | None = None
    due_text: Annotated[str, Field(max_length=200)] | None = None


class PayRequest(BaseModel):
    """Money that moved.

    `amount` absent means the whole outstanding balance, which is what
    "Settle" does. One request shape for both, so settling in full is a part
    payment that happens to cover everything — there is no second code path to
    keep in step.
    """

    model_config = ConfigDict(extra="forbid")

    amount: Annotated[str, Field(min_length=1, max_length=32)] | None = None
    paid_at: dt.datetime | None = None
    note: Annotated[str, Field(max_length=200)] | None = None


class EntryResponse(BaseModel):
    entry: EntryOut

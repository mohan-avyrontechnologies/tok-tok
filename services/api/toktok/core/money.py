"""Amounts, and what it is safe to conclude about them.

The ledger answers one question — who owes whom what — and it is the one
domain in this product where a wrong row is worse than a missing one. A task
nobody wanted is an annoyance; a debt nobody agreed to is an argument with a
friend, and the app would be the thing that started it. Everything here is
shaped by that asymmetry.

## Integers, not floats

Amounts are whole numbers of the currency's smallest unit — paise for rupees,
cents for dollars. `0.1 + 0.2` is not `0.3` in binary floating point, and a
ledger that drifts by a paise per part payment is a ledger nobody can settle.
The conversion happens once, here, on the way in.

## What this module will not guess

A currency it does not recognise, an amount it cannot parse, and a number
with no amount in it all produce nothing. There is no default currency and no
"probably rupees" — the extraction is told to report what was said, and a
sentence that did not say an amount has to be allowed to produce no row at
all.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

#: Which way a debt points, from the ledger owner's side.
#:
#: Two words rather than a signed amount. A negative number in a money column
#: is read wrongly by somebody about half the time, and the two directions
#: have genuinely different consequences: one of them is a thing to chase and
#: the other is a thing to pay.
OWED_TO_ME = "owed_to_me"
OWED_BY_ME = "owed_by_me"
DIRECTIONS = frozenset({OWED_TO_ME, OWED_BY_ME})

#: How many minor units make one major unit, per currency.
#:
#: Only the currencies the product can honestly claim to have been tested
#: with. A currency missing from here is refused rather than assumed to have
#: two decimal places — which is true of most but not of all, and the ones it
#: is false for (yen, dinars) are exactly where the error would be a factor
#: of a hundred.
MINOR_UNITS: dict[str, int] = {
    "INR": 100,
    "USD": 100,
    "EUR": 100,
    "GBP": 100,
    "AED": 100,
    "SGD": 100,
    "AUD": 100,
    "CAD": 100,
    "JPY": 1,
}

#: What to print in front of an amount. Falls back to the code itself, which
#: is informative rather than wrong.
SYMBOLS: dict[str, str] = {
    "INR": "₹",
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "JPY": "¥",
}

#: Words and symbols people actually use, mapped to a code.
#:
#: Indian English is the first audience, so "rupees", "rs", "₹" and "lakh"
#: have to work. A model is asked for an ISO code and does not always give
#: one.
SPOKEN_CURRENCIES: dict[str, str] = {
    "₹": "INR",
    "rs": "INR",
    "rs.": "INR",
    "inr": "INR",
    "rupee": "INR",
    "rupees": "INR",
    "rupay": "INR",
    "roopai": "INR",
    "$": "USD",
    "usd": "USD",
    "dollar": "USD",
    "dollars": "USD",
    "€": "EUR",
    "eur": "EUR",
    "euro": "EUR",
    "euros": "EUR",
    "£": "GBP",
    "gbp": "GBP",
    "pound": "GBP",
    "pounds": "GBP",
    "aed": "AED",
    "dirham": "AED",
    "dirhams": "AED",
    "sgd": "SGD",
    "jpy": "JPY",
    "yen": "JPY",
}

#: Indian number words, which the extraction passes through verbatim often
#: enough to be worth handling. "Two lakh" is 200000, not 2.
MULTIPLIERS: dict[str, int] = {
    "k": 1_000,
    "thousand": 1_000,
    "lakh": 100_000,
    "lakhs": 100_000,
    "lac": 100_000,
    "lacs": 100_000,
    "crore": 10_000_000,
    "crores": 10_000_000,
    "million": 1_000_000,
    "mn": 1_000_000,
}

#: The largest amount this will accept, in major units.
#:
#: Not a limit on anybody's wealth — a guard on a misread transcript. "Two"
#: heard as "two crore" is the kind of error that produces a row nobody can
#: take seriously, and a ledger that contains one stops being believed. Ten
#: crore is far above any plausible personal note and far below the numbers a
#: bad transcription invents.
MAX_MAJOR = 100_000_000

_AMOUNT = re.compile(
    r"""
    (?P<sign>[-+\u2212])?                               # refused below, never applied
    \s*
    (?P<before>[₹$€£¥]|\brs\.?|\binr\b|\busd\b)?   # a symbol in front
    \s*
    # The grouped branch requires at least one comma, and the whole number is
    # followed by a lookahead that refuses a trailing digit or comma. Both
    # guard the same failure, which this got wrong first time round and which
    # is the worst kind of bug a money parser can have: with `*` here, "2000"
    # matched the grouped branch's first three digits and stopped, so the
    # amount came out as 200 — a tenth of the real figure, silently, with no
    # error anywhere. A parser that fails is recoverable; one that is wrong by
    # a factor of ten is a ledger nobody can trust.
    (?P<number>\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![\d,])
    \s*
    (?P<multiplier>k|thousand|lakhs?|lacs?|crores?|million|mn)?
    \s*
    (?P<after>[₹$€£¥]|rs\.?|inr|usd|eur|gbp|aed|sgd|jpy
        |rupees?|rupay|dollars?|euros?|pounds?|dirhams?|yen)?
    """,
    re.IGNORECASE | re.VERBOSE,
)


@dataclass(frozen=True)
class Amount:
    """A sum of money, as an integer of the currency's smallest unit."""

    minor: int
    currency: str

    def __str__(self) -> str:
        return format_amount(self.minor, self.currency)


def minor_units(currency: str) -> int | None:
    """How many minor units are in one of this currency, or None if unknown."""
    return MINOR_UNITS.get((currency or "").strip().upper())


def to_minor(major: object, currency: str) -> int | None:
    """A major-unit amount — 2000, "2,000.50" — as minor units.

    Through `Decimal` rather than `float`, which is the whole reason this
    function exists: `int(20.15 * 100)` is 2014 on this hardware, and that
    rounding error is in the direction of the person being owed slightly less
    than they are owed, every time.

    Returns None for anything it cannot read, for a negative amount — a debt
    has a direction rather than a sign — and for an amount past `MAX_MAJOR`.
    """
    units = minor_units(currency)
    if units is None:
        return None
    try:
        value = Decimal(str(major).replace(",", "").strip())
    except (InvalidOperation, ValueError, AttributeError):
        return None
    if value <= 0 or value > MAX_MAJOR:
        return None
    # Quantised to the currency's precision, half-up: a half-paise does not
    # exist, and rounding down would be a systematic shortfall.
    scaled = (value * units).to_integral_value(rounding="ROUND_HALF_UP")
    return int(scaled) or None


def currency_of(said: object) -> str | None:
    """An ISO code from whatever was said: "rupees", "Rs", "₹", "INR"."""
    text = str(said or "").strip().lower().rstrip(".")
    if not text:
        return None
    code = text.upper()
    if code in MINOR_UNITS:
        return code
    return SPOKEN_CURRENCIES.get(text) or SPOKEN_CURRENCIES.get(text + ".")


def parse_amount(said: object, *, currency: object = None) -> Amount | None:
    """An amount from the words around it, or nothing.

    Takes the extraction's own `currency` when it gave one and otherwise
    reads a symbol or word out of the text — "₹2,000", "2000 rupees",
    "two lakh" (as "2 lakh", which is what the transcript gives).

    Nothing is a perfectly good answer and the common one: most sentences
    with a number in them are not about money, and this is the gate that
    keeps "see you in 2 minutes" out of somebody's ledger.
    """
    text = str(said or "").strip()
    if not text:
        return None

    found = _AMOUNT.search(text)
    if found is None:
        return None

    if found.group("sign") in {"-", "\u2212"}:
        # A debt has a direction, not a sign. `to_minor` already refuses a
        # negative number, but it never saw one: the pattern skipped the minus
        # entirely, so "-500" parsed as a perfectly good 500 and the sign was
        # silently dropped. Refusing here is the difference between an error
        # message and a debt recorded the wrong way round.
        return None

    # The words win over the caller's default.
    #
    # The other way round from the obvious reading, and the reason is that the
    # caller's `currency` is a *fallback* for text that names none — a form
    # field defaulted to INR — while a symbol in the text is something a
    # person actually typed. With the precedence reversed, paying "$50"
    # against a rupee debt parsed as 50 rupees and quietly reduced it: the
    # supplied currency always won, so a mismatch could never be detected.
    code = (
        currency_of(found.group("after"))
        or currency_of(found.group("before"))
        or currency_of(currency)
    )
    if code is None:
        return None

    number = found.group("number")
    multiplier = MULTIPLIERS.get((found.group("multiplier") or "").lower(), 1)
    try:
        major = Decimal(number.replace(",", "")) * multiplier
    except InvalidOperation:
        return None

    minor = to_minor(major, code)
    return Amount(minor=minor, currency=code) if minor else None


def direction_of(said: object) -> str | None:
    """`owed_to_me` or `owed_by_me`, from the extraction's word for it.

    Strict on purpose. This is the field that decides which way the money
    goes, and a value this does not recognise must produce no row rather than
    a guessed direction — a debt recorded backwards is worse than no debt,
    because the person it names will be asked for money they are owed.
    """
    text = str(said or "").strip().lower().replace("-", "_").replace(" ", "_")
    if text in DIRECTIONS:
        return text
    # The handful of phrasings a model reaches for when it ignores the enum.
    return {
        "they_owe_me": OWED_TO_ME,
        "owed_to_me": OWED_TO_ME,
        "incoming": OWED_TO_ME,
        "lent": OWED_TO_ME,
        "i_lent": OWED_TO_ME,
        "receivable": OWED_TO_ME,
        "i_owe": OWED_BY_ME,
        "i_owe_them": OWED_BY_ME,
        "owed_by_me": OWED_BY_ME,
        "outgoing": OWED_BY_ME,
        "borrowed": OWED_BY_ME,
        "i_borrowed": OWED_BY_ME,
        "payable": OWED_BY_ME,
    }.get(text)


def format_amount(minor: int, currency: str) -> str:
    """ "₹2,000" — what a person reads.

    Grouped the Indian way for rupees (2,00,000) and in thousands otherwise,
    because this is read by somebody checking a number they already know, and
    an unfamiliar grouping makes them count digits.

    Trailing zeros are dropped: nobody writes ₹2,000.00 in a note about
    lending a friend money.
    """
    units = minor_units(currency) or 100
    symbol = SYMBOLS.get(currency.upper(), f"{currency.upper()} ")
    whole, fraction = divmod(abs(int(minor)), units)
    grouped = _group_indian(whole) if currency.upper() == "INR" else f"{whole:,}"
    if fraction:
        width = len(str(units)) - 1
        return f"{symbol}{grouped}.{fraction:0{width}d}"
    return f"{symbol}{grouped}"


def _group_indian(whole: int) -> str:
    """2,00,000 — thousands, then every two digits."""
    text = str(whole)
    if len(text) <= 3:
        return text
    head, tail = text[:-3], text[-3:]
    parts: list[str] = []
    while len(head) > 2:
        head, pair = head[:-2], head[-2:]
        parts.insert(0, pair)
    if head:
        parts.insert(0, head)
    return ",".join([*parts, tail])

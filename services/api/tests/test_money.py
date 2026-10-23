"""Amounts, and what the ledger refuses to guess.

Money is the one domain in this product where a wrong row is worse than a
missing one: a task nobody wanted is an annoyance, a debt nobody agreed to is
an argument with a friend. So most of what follows is about *refusing* —
numbers that are not money, currencies nobody named, directions a model
phrased its own way.

The test that earned its place is `test_four_digits_are_four_digits`. The
first version of the pattern put the comma-grouped branch first with a `*`,
so "2000 rupees" matched its first three digits and stopped: the amount came
back as ₹200, a tenth of the real figure, with no error anywhere. A parser
that fails is recoverable. One that is quietly wrong by a factor of ten is a
ledger nobody can trust.
"""

from __future__ import annotations

import pytest

from toktok.core.money import (
    MAX_MAJOR,
    OWED_BY_ME,
    OWED_TO_ME,
    direction_of,
    format_amount,
    minor_units,
    parse_amount,
    to_minor,
)


class TestReadingAnAmount:
    @pytest.mark.parametrize(
        ("said", "minor", "currency"),
        [
            ("2000 rupees", 200_000, "INR"),
            ("₹2,000", 200_000, "INR"),
            ("Rs. 500", 50_000, "INR"),
            ("rs 500", 50_000, "INR"),
            ("500 Rs", 50_000, "INR"),
            ("2 lakh rupees", 20_000_000, "INR"),
            ("1,00,000 rupees", 10_000_000, "INR"),
            ("20.15 dollars", 2_015, "USD"),
            ("$20.15", 2_015, "USD"),
            ("100 yen", 100, "JPY"),
        ],
    )
    def test_the_ways_people_write_money(self, said: str, minor: int, currency: str) -> None:
        amount = parse_amount(said)

        assert amount is not None, said
        assert (amount.minor, amount.currency) == (minor, currency)

    def test_four_digits_are_four_digits(self) -> None:
        """The bug this module nearly shipped with.

        With the grouped branch allowed to match zero commas, "2000" matched
        "200" and the rest of the number was simply left behind — a tenfold
        error, silently, in the one place where being wrong is worse than
        failing. Pinned at four and five digits because three is where the
        first branch stops and the error starts.
        """
        assert parse_amount("2000 rupees").minor == 200_000  # type: ignore[union-attr]
        assert parse_amount("12345 rupees").minor == 1_234_500  # type: ignore[union-attr]
        assert parse_amount("100000 rupees").minor == 10_000_000  # type: ignore[union-attr]

    def test_the_fraction_survives_the_conversion(self) -> None:
        # Through `Decimal`, not `float`: `int(20.15 * 100)` is 2014 on this
        # hardware, and the error is always in the direction of somebody
        # being owed slightly less than they are owed.
        assert to_minor("20.15", "USD") == 2_015
        assert to_minor("0.10", "USD") == 10
        assert to_minor("1.005", "USD") == 101  # half-up, not truncated

    @pytest.mark.parametrize(
        "said",
        [
            "see you in 2 minutes",
            "I'll call at 5",
            "the 2000 report",
            "",
            None,
            "nothing numeric here",
        ],
    )
    def test_a_number_is_not_an_amount(self, said: str | None) -> None:
        """The gate that keeps the ledger honest.

        Most sentences with a number in them are not about money. Without a
        named currency this refuses, and that refusal is the only thing
        standing between "see you in 2 minutes" and a ₹2 debt.
        """
        assert parse_amount(said) is None

    def test_a_minus_sign_is_refused_and_never_dropped(self) -> None:
        """The second bug this module nearly shipped with.

        The pattern skipped the sign entirely, so "-500" parsed as a
        perfectly good 500: `to_minor` refuses a negative number but was
        never shown one. Dropping a sign silently is how a debt gets recorded
        the wrong way round, which is the one error a ledger cannot recover
        from on its own — the person it names will be asked for money they
        are in fact owed.
        """
        assert parse_amount("-500", currency="INR") is None
        assert parse_amount("\u2212500", currency="INR") is None
        # A plus is harmless and means what it says.
        assert parse_amount("+500", currency="INR") is not None

    def test_the_words_beat_the_supplied_currency(self) -> None:
        """Which is the other way round from the obvious reading.

        The caller's `currency` is a fallback for text that names none — a
        form field defaulted to INR. A symbol in the text is something a
        person actually typed, and it has to win: with the precedence
        reversed, paying "$50" against a rupee debt parsed as 50 rupees and
        quietly reduced it, because the supplied currency always won and the
        mismatch could never be detected.
        """
        dollars = parse_amount("$50", currency="INR")
        assert dollars is not None and dollars.currency == "USD"

        rupees = parse_amount("2000 rupees", currency="USD")
        assert rupees is not None and rupees.currency == "INR"

    def test_a_bare_number_needs_the_extraction_to_name_the_currency(self) -> None:
        # No default and no "probably rupees". The model is asked what was
        # said; a sentence that named no currency produces no row unless the
        # caller supplies one from elsewhere.
        assert parse_amount("2000") is None
        amount = parse_amount("2000", currency="INR")
        assert amount is not None and amount.minor == 200_000

    def test_a_currency_nobody_tested_is_refused(self) -> None:
        # Rather than assumed to have two decimal places, which is true of
        # most currencies and false for exactly the ones where the mistake is
        # a factor of a hundred.
        assert parse_amount("2000", currency="KWD") is None
        assert minor_units("KWD") is None

    def test_yen_has_no_minor_unit(self) -> None:
        # The case the blanket assumption would get wrong by a hundred.
        assert minor_units("JPY") == 1
        assert to_minor("100", "JPY") == 100

    def test_nothing_negative_and_nothing_absurd(self) -> None:
        # A debt has a direction, not a sign — see `direction_of`. And a
        # transcript that heard "two crore" for "two" must not produce a row
        # anybody has to take seriously.
        assert to_minor("-500", "INR") is None
        assert to_minor("0", "INR") is None
        assert to_minor(MAX_MAJOR + 1, "INR") is None


class TestWhichWayItPoints:
    @pytest.mark.parametrize(
        ("said", "expected"),
        [
            ("owed_to_me", OWED_TO_ME),
            ("they owe me", OWED_TO_ME),
            ("lent", OWED_TO_ME),
            ("receivable", OWED_TO_ME),
            ("owed_by_me", OWED_BY_ME),
            ("i owe them", OWED_BY_ME),
            ("borrowed", OWED_BY_ME),
            ("payable", OWED_BY_ME),
        ],
    )
    def test_the_phrasings_a_model_reaches_for(self, said: str, expected: str) -> None:
        assert direction_of(said) == expected

    @pytest.mark.parametrize("said", ["sideways", "", None, "both", "unclear", "0"])
    def test_a_direction_it_does_not_recognise_produces_nothing(self, said: str | None) -> None:
        """Strict on purpose, and this is the strictest thing in the module.

        A debt recorded backwards is worse than no debt at all: the person it
        names will be asked for money they are in fact owed. There is no
        sensible default here, so an unrecognised value has to mean no row.
        """
        assert direction_of(said) is None


class TestWhatAPersonReads:
    @pytest.mark.parametrize(
        ("minor", "currency", "shown"),
        [
            (200_000, "INR", "₹2,000"),
            (10_000_000, "INR", "₹1,00,000"),
            (2_000_000_000, "INR", "₹2,00,00,000"),
            (50, "INR", "₹0.50"),
            (2_015, "USD", "$20.15"),
            (200_000, "USD", "$2,000"),
            (100, "JPY", "¥100"),
        ],
    )
    def test_it_is_grouped_the_way_the_reader_groups_it(
        self, minor: int, currency: str, shown: str
    ) -> None:
        # Rupees the Indian way, everything else in thousands. This is read by
        # somebody checking a number they already know, and an unfamiliar
        # grouping makes them count digits.
        assert format_amount(minor, currency) == shown

    def test_round_amounts_lose_the_decimals(self) -> None:
        # Nobody writes ₹2,000.00 in a note about lending a friend money.
        assert format_amount(200_000, "INR") == "₹2,000"

    def test_an_unknown_currency_still_prints_something(self) -> None:
        # The code instead of a symbol: informative rather than wrong, and
        # this is the last step before a person reads it.
        assert "KWD" in format_amount(2_000, "KWD")

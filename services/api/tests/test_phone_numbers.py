"""Phone-number equality, which the never-record promise rests on.

A list whose job is "never" has two failure directions and they are not
symmetric: matching too narrowly records somebody who was promised otherwise,
matching too broadly silences recording for strangers. These tests pin both
edges.
"""

from __future__ import annotations

from toktok.core.phone import normalise_number, numbers_match


class TestNormalising:
    def test_formatting_is_not_identity(self) -> None:
        assert normalise_number("+91 98765-43210") == "+919876543210"
        assert normalise_number("(040) 2345.6789") == "04023456789"

    def test_the_plus_survives_and_is_the_only_thing_that_does(self) -> None:
        # "+" says a country code follows, which "00" and bare national
        # numbers do not — it is identity, not formatting.
        assert normalise_number("+91 98765 43210").startswith("+")
        assert normalise_number("98765 43210") == "9876543210"

    def test_nothing_in_nothing_out(self) -> None:
        assert normalise_number(None) == ""
        assert normalise_number("   ") == ""
        assert normalise_number("+") == ""
        assert normalise_number("ext.") == ""


class TestMatching:
    def test_the_three_spellings_of_one_caller(self) -> None:
        """The actual bug this module exists to prevent: the same phone shows
        the same line three ways in one week."""
        assert numbers_match("+919876543210", "09876543210")
        assert numbers_match("+91 98765 43210", "9876543210")
        assert numbers_match("09876543210", "9876543210")

    def test_different_lines_do_not_collide_on_short_suffixes(self) -> None:
        # Suffix matching needs ten digits on both sides. Seven-digit
        # agreement between different mobiles is common enough to matter on a
        # never-record list.
        assert not numbers_match("4321098", "999 432 1098")

    def test_short_numbers_match_only_exactly(self) -> None:
        assert numbers_match("1909", "1909")
        assert not numbers_match("1909", "1908")

    def test_empty_matches_nothing_including_empty(self) -> None:
        """A never-record entry with no number must not suppress recording of
        every unidentified call."""
        assert not numbers_match("", "")
        assert not numbers_match(None, "+919876543210")
        assert not numbers_match("+919876543210", "")

"""Which script text is written in, and what that does and does not prove.

Every bug this module was written for came from trusting a claim about
language that nothing had checked. A Telugu conversation recorded under the
English chip came back with a Hindi summary, was stored as English because
that is what the chip said, and so was never translated — the row already
"was" English.

The asymmetry in `contradicts` is the subtle part and gets the most tests: a
Telugu transcript in Telugu characters *disproves* "this is Hindi", while the
same transcript romanised proves nothing at all, because every language here
can be written in Latin letters.
"""

from __future__ import annotations

import pytest

from toktok.core.scripts import (
    DEVANAGARI,
    LATIN,
    TELUGU,
    contradicts,
    is_mixed,
    script_of,
    scripts_in,
)

TELUGU_LINE = "ఒక థమ్స్ అప్ తీసుకోరావాలి"
HINDI_LINE = "शुक्रवार को राहुल को दो हज़ार रुपये देना है"
ENGLISH_LINE = "Give two thousand rupees to Rahul on Friday"
#: What the Hindi chip actually produced, and the bug it is.
ROMANISED_HINDI = "Rahul ko is Friday ko do hazaar rupaye dena hai"


class TestWhatScriptThisIs:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            (TELUGU_LINE, TELUGU),
            (HINDI_LINE, DEVANAGARI),
            (ENGLISH_LINE, LATIN),
            (ROMANISED_HINDI, LATIN),
        ],
    )
    def test_the_obvious_cases(self, text: str, expected: str) -> None:
        assert script_of(text) == expected

    def test_a_few_foreign_words_do_not_change_the_answer(self) -> None:
        # A sentence is routinely a mix. An English summary of a Telugu
        # meeting names people; Devanagari prose carries "Friday" and digits.
        # The question is what the text is *written in*.
        assert script_of("शुक्रवार को Rahul को देना है") == DEVANAGARI
        assert script_of("Give ₹2000 to Rahul on Friday") == LATIN

    @pytest.mark.parametrize("text", ["", None, "₹2,000", "2026-10-23", "   ", "·"])
    def test_text_with_no_letters_has_no_script(self, text: str | None) -> None:
        # Not Latin. Digits, punctuation and currency symbols are
        # script-neutral, and counting them would make "₹2,000" look like an
        # English sentence — which is exactly the sort of false positive that
        # would make the checks below fire on nothing.
        assert script_of(text) is None

    def test_a_genuine_half_and_half_has_no_one_script(self) -> None:
        # Three situations collapse to None — no letters, no text, and a real
        # mixture — because every caller treats them identically: nothing to
        # go on.
        assert script_of("Rahul రాహుల్") is None

    def test_digits_and_symbols_are_not_counted(self) -> None:
        assert scripts_in("₹2,000 · 2026") == {}


class TestWhetherAScreenIsReadable:
    def test_a_name_in_another_script_is_mixed(self) -> None:
        """The bug a reader sees, stated as a test.

        "Give ₹2000 to దినేశ" is not unreadable because of the rupee sign. It
        is unreadable because half the words are in characters the reader
        cannot read, and the same sentence with "Dinesh" is fine.
        """
        assert is_mixed("Give ₹2000 to దినేశ", expected=LATIN) is True
        assert is_mixed("Give ₹2000 to Dinesh", expected=LATIN) is False

    def test_an_english_date_beside_a_telugu_name_is_mixed(self) -> None:
        # "శారథ్ · This Friday" — one field, two scripts, and the reader can
        # read one of them.
        assert is_mixed("శారథ్ · This Friday", expected=LATIN) is True
        assert is_mixed("శారథ్ · ఈ శుక్రవారం", expected=TELUGU) is False

    def test_romanised_hindi_is_mixed_when_devanagari_was_asked_for(self) -> None:
        # The second reported bug. The Hindi chip produced Latin letters, and
        # this is the check that catches it.
        assert is_mixed(ROMANISED_HINDI, expected=DEVANAGARI) is True
        assert is_mixed(HINDI_LINE, expected=DEVANAGARI) is False

    def test_a_field_with_no_letters_is_never_mixed(self) -> None:
        # An amount is an amount in every language. Flagging "₹2,000" would
        # make every screen look broken.
        assert is_mixed("₹2,000", expected=DEVANAGARI) is False
        assert is_mixed("", expected=LATIN) is False


class TestWhatTheCharactersDisprove:
    def test_telugu_characters_disprove_a_claim_of_hindi(self) -> None:
        """The first reported bug, as the check that would have caught it.

        The model said the recording was Hindi. The transcript was in Telugu
        characters. One of those is evidence and the other is an opinion.
        """
        assert contradicts(TELUGU_LINE, claimed_script=DEVANAGARI) is True

    def test_and_the_other_way_round(self) -> None:
        assert contradicts(HINDI_LINE, claimed_script=TELUGU) is True

    def test_a_claim_that_matches_the_characters_stands(self) -> None:
        assert contradicts(TELUGU_LINE, claimed_script=TELUGU) is False
        assert contradicts(HINDI_LINE, claimed_script=DEVANAGARI) is False

    def test_romanised_speech_contradicts_nothing(self) -> None:
        """The asymmetry, and the reason this returns False so often.

        Every language here can be written in Latin letters, and most of what
        the recogniser returns for Telugu *is* romanised. Treating Latin as
        evidence would reject a correct claim about exactly the recordings
        this product is used for most.
        """
        assert contradicts(ROMANISED_HINDI, claimed_script=DEVANAGARI) is False
        assert contradicts("Oka Thums Up teesukuravali", claimed_script=TELUGU) is False
        assert contradicts(ENGLISH_LINE, claimed_script=TELUGU) is False

    def test_a_claim_about_a_latin_language_is_never_contradicted(self) -> None:
        # Nothing in Telugu characters disproves "this recording is English":
        # a transcript can quote a name, and an English claim is about the
        # language rather than the alphabet. The Indic-only rule covers it.
        assert contradicts(TELUGU_LINE, claimed_script=LATIN) is False

    @pytest.mark.parametrize("text", ["", None, "₹2,000"])
    def test_nothing_to_read_disproves_nothing(self, text: str | None) -> None:
        assert contradicts(text, claimed_script=DEVANAGARI) is False

    def test_a_neighbouring_indic_script_still_contradicts(self) -> None:
        # Kannada and Tamil are close enough to Telugu on screen that a
        # recogniser confuses them. A wrong one should read as "an Indic
        # script that is not the claimed one" rather than as unknown.
        assert contradicts("ಒಂದು ಥಮ್ಸ್ ಅಪ್", claimed_script=TELUGU) is True

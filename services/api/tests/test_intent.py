"""Pulling the routing instruction out of what was said.

These are pure-function tests: no database, no network, no model. The rules
under test are the fallback used when no LLM is configured, so their job is
not to be clever — it is to recognise the phrasings people actually use and
to decline, visibly, on everything else.

The brief's own three sentences are the first three tests. A routing feature
that cannot route its own examples is not finished.
"""

from __future__ import annotations

import pytest

from toktok.core.intent import extract, split_names


class TestTheBriefsSentences:
    def test_send_this_to_two_people(self) -> None:
        result = extract("Standup moved to ten. Send this to Abhilash and Uday.")

        assert result.intent == "send_message"
        assert result.recipients == ("Abhilash", "Uday")
        # The instruction is stripped: delivering it verbatim would read as
        # though the speaker were talking to themselves.
        assert result.message_body == "Standup moved to ten"

    def test_tell_someone_that_something(self) -> None:
        """The message comes *after* the name in this shape.

        Read as a trailing instruction, the whole sentence becomes the name
        and the message reaches nobody.
        """
        result = extract("Tell Abhilash that the login logic needs to be completed today.")

        assert result.intent == "send_message"
        assert result.recipients == ("Abhilash",)
        assert result.message_body == "the login logic needs to be completed today"

    def test_send_this_to_a_group(self) -> None:
        """The name is carried through as spoken; who "the developers" are is
        the resolver's question, not this layer's."""
        result = extract("Ship it tomorrow. Send this to the developers.")

        assert result.intent == "send_message"
        assert result.recipients == ("the developers",)
        assert result.message_body == "Ship it tomorrow"


class TestLeadingAndTrailingForms:
    def test_both_halves_survive_a_leading_instruction(self) -> None:
        result = extract("Standup moved. Tell Abhilash that it starts late.")

        assert result.recipients == ("Abhilash",)
        # Neither sentence is dropped.
        assert "Standup moved" in result.message_body
        assert "it starts late" in result.message_body

    def test_a_closing_instruction_outranks_an_earlier_tell(self) -> None:
        """ "Send this to X" at the end is addressed to the app.

        The "tell Priya" in front of it is the speaker quoting themselves,
        and the message goes where the closing instruction says.
        """
        result = extract("Tell Priya that the build broke. Send this to Uday.")

        assert result.recipients == ("Uday",)
        assert "the build broke" in result.message_body

    def test_several_recipients_in_a_leading_instruction(self) -> None:
        result = extract("Tell Abhilash and Uday that the release is cut.")

        assert result.recipients == ("Abhilash", "Uday")
        assert result.message_body == "the release is cut"

    def test_a_bare_address_still_works(self) -> None:
        result = extract("The build is green. Ping Abhilash.")

        assert result.recipients == ("Abhilash",)
        assert result.message_body == "The build is green"


class TestRegionalPhrasings:
    @pytest.mark.parametrize(
        ("transcript", "expected"),
        [
            ("Kal meeting hai, Abhilash ko bhejo", "Abhilash"),
            ("कल मीटिंग है, अभिलाष को भेजो", "अभिलाष"),
            ("Repu meeting undi, Abhilash ki pampu", "Abhilash"),
            ("రేపు మీటింగ్ ఉంది, అభిలాష్ కి పంపు", "అభిలాష్"),
        ],
    )
    def test_trailing_instructions(self, transcript: str, expected: str) -> None:
        result = extract(transcript)

        assert result.intent == "send_message"
        assert result.recipients == (expected,)

    def test_a_message_before_the_names_is_kept(self) -> None:
        """The postposition comes after the name, so nothing marks where the
        recipient list starts. Read too greedily, the dictated message becomes
        part of the recipient list and is lost."""
        result = extract("Kal meeting hai, Abhilash ko bhejo")

        assert result.recipients == ("Abhilash",)
        assert result.message_body == "Kal meeting hai"

    def test_a_comma_separated_list_is_still_a_list_of_names(self) -> None:
        """The other side of the same judgement: short parts are names."""
        result = extract("Abhilash, Uday ko bhejo")

        assert result.recipients == ("Abhilash", "Uday")

    def test_telugu_names_joined_by_mariyu(self) -> None:
        result = extract("అభిలాష్ మరియు ఉదయ్ కి పంపు")

        assert result.recipients == ("అభిలాష్", "ఉదయ్")

    @pytest.mark.parametrize(
        ("transcript", "expected", "body"),
        [
            ("Abhilash ko bolo ki kal meeting hai", "Abhilash", "kal meeting hai"),
            ("अभिलाष को कहो कि कल मीटिंग है", "अभिलाष", "कल मीटिंग है"),
            ("Abhilash ki cheppu repu meeting undi", "Abhilash", "repu meeting undi"),
        ],
    )
    def test_leading_instructions(self, transcript: str, expected: str, body: str) -> None:
        result = extract(transcript)

        assert result.intent == "send_message"
        assert result.recipients == (expected,)
        assert result.message_body == body


class TestDeclining:
    """Declining is a normal outcome, not a failure.

    An extractor that guesses produces exactly the confident-but-wrong
    delivery this feature cannot afford.
    """

    def test_a_message_with_no_instruction_is_declined(self) -> None:
        result = extract("The login logic needs to be completed today.")

        assert result.intent == "unknown"
        assert result.recipients == ()
        # The words are kept so the composer can still offer them.
        assert result.message_body == "The login logic needs to be completed today."

    def test_nothing_said_is_declined(self) -> None:
        assert extract("   ").intent == "unknown"

    def test_a_name_boundary_that_would_be_a_guess_is_declined(self) -> None:
        """ "Tell Abhilash the login logic is broken" has no complementiser.

        Where the name stops and the message starts is unknowable here, and
        inventing a boundary is how a message reaches the wrong person.
        """
        result = extract("Tell Abhilash the login logic needs to be completed today")

        assert result.recipients == ()
        assert result.intent == "unknown"

    def test_a_vague_recipient_is_passed_on_rather_than_interpreted(self) -> None:
        """This layer does not decide who anyone is.

        "whoever is still awake" is carried through as spoken; deciding it
        matches nobody is the resolver's job, and it declines rather than
        picking the closest warm body.
        """
        result = extract("Send this to whoever is still awake")

        assert result.recipients == ("whoever is still awake",)


class TestSplittingNames:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Abhilash and Uday", ("Abhilash", "Uday")),
            ("Abhilash, Uday and Priya", ("Abhilash", "Uday", "Priya")),
            ("Abhilash aur Uday", ("Abhilash", "Uday")),
            ("అభిలాష్ మరియు ఉదయ్", ("అభిలాష్", "ఉదయ్")),
            ("Abhilash & Uday", ("Abhilash", "Uday")),
            # Politeness is not a person.
            ("Abhilash, please", ("Abhilash",)),
            ("Abhilash and Abhilash", ("Abhilash",)),
        ],
    )
    def test_splitting(self, raw: str, expected: tuple[str, ...]) -> None:
        assert split_names(raw) == expected


class TestTheDanda:
    """Hindi and Telugu end a sentence with । , not with a full stop.

    This was missed first time round: every clause pattern spelled sentence
    punctuation as ``[.!?]``, so native-script input broke in two different
    ways at once. A trailing "...भेजो।" matched nothing and the message was
    not routed at all; a danda *between* two sentences stopped reading as a
    boundary, so the preceding sentence was swallowed into the name and the
    dictated message was lost. Romanised input ending in "." kept working,
    which is exactly why it went unnoticed.
    """

    @pytest.mark.parametrize(
        ("transcript", "recipients", "body"),
        [
            # Trailing danda: the instruction itself has to be recognised.
            ("अभिलाष को भेजो।", ("अभिलाष",), ""),
            ("అభిలాష్ కి పంపు।", ("అభిలాష్",), ""),
            # Danda as a sentence boundary: the message before it is kept,
            # and must not become part of the name.
            ("कल मीटिंग है। अभिलाष को भेजो।", ("अभिलाष",), "कल मीटिंग है"),
            ("రేపు మీటింగ్। అభిలాష్ కి పంపు।", ("అభిలాష్",), "రేపు మీటింగ్"),
            # Message-last forms, closed with a danda.
            ("अभिलाष को बोलो कि कल मीटिंग है।", ("अभिलाष",), "कल मीटिंग है"),
            ("అభిలాష్ కి చెప్పు రేపు మీటింగ్ ఉంది।", ("అభిలాష్",), "రేపు మీటింగ్ ఉంది"),
        ],
    )
    def test_a_danda_ends_a_sentence(
        self, transcript: str, recipients: tuple[str, ...], body: str
    ) -> None:
        result = extract(transcript)

        assert result.intent == "send_message"
        assert result.recipients == recipients
        assert result.message_body == body

    def test_two_names_survive_a_danda(self) -> None:
        """The bound on a name list is what stops a sentence being read as
        one, and it only works if the danda delimits sentences."""
        result = extract("రేపు మీటింగ్। అభిలాష్ మరియు ఉదయ్ కి పంపు।")

        assert result.recipients == ("అభిలాష్", "ఉదయ్")
        assert result.message_body == "రేపు మీటింగ్"

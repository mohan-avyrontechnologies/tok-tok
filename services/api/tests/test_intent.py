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

from toktok.core.intent import extract, polish, split_names


class TestTheBriefsSentences:
    def test_send_this_to_two_people(self) -> None:
        result = extract("Standup moved to ten. Send this to Abhilash and Uday.")

        assert result.intent == "send_message"
        assert result.recipients == ("Abhilash", "Uday")
        # The instruction is stripped: delivering it verbatim would read as
        # though the speaker were talking to themselves.
        assert result.message_body == "Standup moved to ten."

    def test_tell_someone_that_something(self) -> None:
        """The message comes *after* the name in this shape.

        Read as a trailing instruction, the whole sentence becomes the name
        and the message reaches nobody.
        """
        result = extract("Tell Abhilash that the login logic needs to be completed today.")

        assert result.intent == "send_message"
        assert result.recipients == ("Abhilash",)
        assert result.message_body == "The login logic needs to be completed today."

    def test_send_this_to_a_group(self) -> None:
        """The name is carried through as spoken; who "the developers" are is
        the resolver's question, not this layer's."""
        result = extract("Ship it tomorrow. Send this to the developers.")

        assert result.intent == "send_message"
        assert result.recipients == ("the developers",)
        assert result.message_body == "Ship it tomorrow."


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
        assert result.message_body == "The release is cut."

    def test_a_bare_address_still_works(self) -> None:
        result = extract("The build is green. Ping Abhilash.")

        assert result.recipients == ("Abhilash",)
        assert result.message_body == "The build is green."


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
        assert result.message_body == "Kal meeting hai."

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
            ("Abhilash ko bolo ki kal meeting hai", "Abhilash", "Kal meeting hai."),
            ("अभिलाष को कहो कि कल मीटिंग है", "अभिलाष", "कल मीटिंग है"),
            ("Abhilash ki cheppu repu meeting undi", "Abhilash", "Repu meeting undi."),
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

    def test_an_uncapitalised_name_boundary_is_still_declined(self) -> None:
        """Without a complementiser *or* capitalisation, there is no evidence.

        "tell abhilash the login logic needs finishing" gives the parser
        nothing: no "that" to mark where the name ends, and no capital letter
        either. Inventing a boundary here is how a message reaches the wrong
        person, so it declines and the speaker is asked.
        """
        result = extract("tell abhilash the login logic needs to be completed today")

        assert result.recipients == ()
        assert result.intent == "unknown"

    def test_a_capitalised_name_is_a_boundary_rather_than_a_guess(self) -> None:
        """The same sentence, capitalised, *is* resolvable.

        This is a deliberate change of policy from the first cut, which
        declined every sentence without a complementiser. Speech translation
        does not produce complementisers reliably — "Tell Abhilash the login
        logic needs finishing today" is the ordinary output — and declining
        all of it would make the feature useless for the input it now
        actually receives.

        Capitalisation is the evidence, and it is sound evidence here
        precisely because this text came from a translation model rather than
        from a keyboard. The resolver is still the backstop: a name it cannot
        settle is asked about, never guessed.
        """
        result = extract("Tell Abhilash the login logic needs to be completed today")

        assert result.intent == "send_message"
        assert result.recipients == ("Abhilash",)
        assert result.message_body == "The login logic needs to be completed today."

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


class TestWhatSpeechTranslationProduces:
    """The shapes that now actually arrive.

    Since P8 the transcript reaching this module is English produced by a
    speech *translation* model, not English typed by a person. It re-orders
    the sentence into ordinary English — instruction first, message after —
    and splits it into two sentences about as often as one. Every string in
    this class is real output observed from Sarvam for the brief's own
    example, spoken in Telugu, Hindi and English.
    """

    def test_the_briefs_telugu_example(self) -> None:
        """Spoken: "Abhilash ki ee message pampinchu, login logic ivala
        complete cheyyali ani cheppu"."""
        result = extract(
            "Send this message to Abhilash. Tell him to complete the login logic today."
        )

        assert result.intent == "send_message"
        assert result.recipients == ("Abhilash",)
        # "Tell him to X" is a request being relayed, so it is delivered as
        # one. Sending "Tell him to complete the login logic" to Abhilash
        # would read as though it were about somebody else.
        assert result.message_body == "Please complete the login logic today."

    def test_the_briefs_hindi_example(self) -> None:
        result = extract(
            "Send this message to Abhilash and tell him that the login logic "
            "needs to be completed today."
        )

        assert result.recipients == ("Abhilash",)
        assert result.message_body == "The login logic needs to be completed today."

    def test_the_briefs_english_example(self) -> None:
        result = extract(
            "Send this message to Abhilash, tell him the login logic needs to be completed today."
        )

        assert result.recipients == ("Abhilash",)
        assert result.message_body == "The login logic needs to be completed today."

    def test_a_full_stop_separates_the_halves_as_readily_as_a_comma(self) -> None:
        """The two-sentence split is the case a comma-only rule got wrong.

        It delivered "Tell him to complete the login logic today" as the
        message, which reaches the recipient reading as though it were about
        someone else entirely.
        """
        comma = extract("Send this to Uday, tell him that the build is green.")
        stop = extract("Send this to Uday. Tell him that the build is green.")

        assert comma.recipients == stop.recipients == ("Uday",)
        assert comma.message_body == stop.message_body == "The build is green."

    def test_instruction_first_with_no_verb_introducing_the_message(self) -> None:
        result = extract("Send this to Abhilash and Uday, the standup moved to ten.")

        assert result.recipients == ("Abhilash", "Uday")
        assert result.message_body == "The standup moved to ten."

    def test_a_relayed_request_reads_as_a_request(self) -> None:
        result = extract("Ask Priya to review the release notes.")

        assert result.recipients == ("Priya",)
        assert result.message_body == "Please review the release notes."


class TestPolish:
    """Extracted clauses have to read like written sentences.

    Pulling a clause out of the middle of a sentence leaves it lower-cased
    and unpunctuated, which looks like a fragment once it lands in a chat
    bubble on its own.
    """

    def test_an_english_body_is_capitalised_and_closed(self) -> None:
        assert polish("the build is green") == "The build is green."

    def test_existing_punctuation_is_left_alone(self) -> None:
        assert polish("Is the build green?") == "Is the build green?"
        assert polish("Ship it!") == "Ship it!"

    def test_an_indic_body_is_not_given_a_full_stop(self) -> None:
        """Devanagari and Telugu close with a danda, not a period.

        Appending one punctuates the sentence twice over, in two different
        traditions at once.
        """
        assert polish("कल मीटिंग है") == "कल मीटिंग है"
        assert polish("రేపు మీటింగ్") == "రేపు మీటింగ్"

    def test_empty_stays_empty(self) -> None:
        assert polish("") == ""
        assert polish("   ") == ""


class TestSpeechHasNoPunctuation:
    """ "Hi hello send to Sharath" — the shape voice routing exists for.

    Typed, people write "Hi hello, send to Sharath" and the comma marks where
    the message stops and the instruction begins. Spoken, there is no comma:
    the translation model returns one run of words, and it has no reason to
    invent punctuation the speaker did not pause for.

    Requiring that comma meant the instruction-last form matched every way of
    saying it except the one that actually arrives from a microphone, and the
    panel answered a plainly addressed message with "No recipient was named".
    """

    def test_a_message_before_the_instruction_needs_no_comma(self) -> None:
        result = extract("Hi hello send to Sharath")

        assert result.intent == "send_message"
        assert result.recipients == ("Sharath",)
        assert result.message_body == "Hi hello."

    def test_the_punctuated_form_still_reads_the_same(self) -> None:
        spoken = extract("Hi hello send to Sharath")
        typed = extract("Hi hello, send to Sharath")

        assert spoken.recipients == typed.recipients
        assert spoken.message_body == typed.message_body

    def test_a_longer_message_still_splits_at_the_instruction(self) -> None:
        result = extract("The standup moved to ten send this to Abhilash and Uday")

        assert result.recipients == ("Abhilash", "Uday")
        assert result.message_body == "The standup moved to ten."

    def test_a_sentence_with_no_instruction_is_still_unknown(self) -> None:
        """Widening the boundary must not make everything look like routing."""
        result = extract("I have no idea what this is about")

        assert result.intent == "unknown"
        assert result.recipients == ()

"""Which messages are announced, to whom, and in what words.

Three rules, and all three fail quietly in opposite directions. A category
announced that should not be is a phone talking in a meeting; one silenced
that should not be is the feature not existing. A group message announced
to everybody turns one message into nine interruptions. And a line built
wrongly appears on a lock screen, which is the one place nobody can edit it
afterwards.

The classifier's judgement — whether "lunch?" is personal — is not tested
here. That is a live model call, checked by hand against a handful of real
messages and recorded in the commit. What is tested is everything the
judgement feeds into, because that is the part that stays wrong once it is
wrong.
"""

from __future__ import annotations

import pytest

from toktok.core.announcements import (
    ANNOUNCING,
    CATEGORIES,
    CHIT_CHAT_MAX_CHARS,
    CLASSIFY_SCHEMA,
    addressed_in_group,
    announcement_line,
    announces,
    clip_name,
    normalise_category,
    obviously_chit_chat,
)

MEMBERS = {"u1": "Uday", "u2": "Abhilash", "u3": "Priya"}


class TestTheCategorySet:
    def test_the_schema_offers_exactly_the_known_categories(self) -> None:
        """A model that invents one produces a label nothing can render.

        The spoken clip, the per-person setting and the chat label are all
        keyed on this set, so the enum in the schema and the tuple the rest
        of the code reads have to be the same list.
        """
        assert CLASSIFY_SCHEMA["properties"]["category"]["enum"] == list(CATEGORIES)

    def test_the_silent_two_are_not_announcing(self) -> None:
        # `personal` because a phone saying "you got a personal message" in
        # an open-plan office is worse than silence; `other` because it is
        # where the model puts everything it was unsure about.
        assert "personal" not in ANNOUNCING
        assert "other" not in ANNOUNCING

    def test_every_announcing_category_is_a_real_one(self) -> None:
        assert set(CATEGORIES) >= ANNOUNCING

    @pytest.mark.parametrize("junk", ["", "  ", None, "follow-up-ish", "MEETING!", 7])
    def test_anything_unrecognised_becomes_the_silent_option(self, junk: object) -> None:
        """Falling through must not announce.

        `other` is not announcing, so a model typo costs a label and not an
        interruption. Defaulting to the nearest work category instead would
        make a malformed response speak.
        """
        assert normalise_category(junk) == "other"
        assert normalise_category(junk) not in ANNOUNCING

    def test_a_well_formed_category_survives_casing_and_space(self) -> None:
        assert normalise_category("  Meeting ") == "meeting"


class TestWhoGetsInterrupted:
    def test_a_work_category_announces_by_default(self) -> None:
        # `None` is "has not chosen". A new setting that silently defaults
        # to off is a feature nobody finds.
        assert announces("meeting", enabled=True, chosen=None) is True

    @pytest.mark.parametrize("category", ["personal", "other"])
    def test_the_silent_two_never_announce(self, category: str) -> None:
        """Not even for somebody who ticked them.

        The setting offers the announcing categories; a stored value
        outside them would be a mistake the product should not honour.
        """
        assert announces(category, enabled=True, chosen={category}) is False

    def test_the_switch_wins_over_everything(self) -> None:
        assert announces("urgent", enabled=False, chosen=None) is False
        assert announces("urgent", enabled=False, chosen={"urgent"}) is False

    def test_an_empty_choice_is_not_the_same_as_no_choice(self) -> None:
        """The distinction the nullable column exists for.

        `None` is somebody who never opened the screen and should hear the
        default set. `set()` is somebody who opened it and turned every one
        off, and must hear nothing. Collapsing them turns "silence me" into
        "announce everything".
        """
        assert announces("meeting", enabled=True, chosen=None) is True
        assert announces("meeting", enabled=True, chosen=set()) is False

    def test_only_the_chosen_ones_announce(self) -> None:
        chosen = {"urgent", "payment"}
        assert announces("urgent", enabled=True, chosen=chosen) is True
        assert announces("meeting", enabled=True, chosen=chosen) is False


class TestWhoAGroupMessageWasFor:
    def test_a_named_member_is_found(self) -> None:
        assert addressed_in_group(addressed=["Uday"], member_names=MEMBERS) == {"u1"}

    def test_matching_survives_casing_and_stray_space(self) -> None:
        """A name goes to a model and comes back through JSON.

        Insisting on byte equality would mean "uday" missing "Uday" and the
        announcement going nowhere — a silent failure, which is the worst
        kind here because nothing reports it.
        """
        assert addressed_in_group(addressed=["  uday "], member_names=MEMBERS) == {"u1"}

    def test_a_name_that_is_not_a_member_is_dropped(self) -> None:
        # A hallucinated name silences the message rather than waking
        # somebody who was never in the conversation.
        assert addressed_in_group(addressed=["Rajesh"], member_names=MEMBERS) == set()

    def test_nobody_addressed_is_nobody_announced(self) -> None:
        """The common case, and it should be quiet.

        Most group messages are addressed to the room. Treating that as
        "everybody" is what turns one message into nine interruptions.
        """
        assert addressed_in_group(addressed=[], member_names=MEMBERS) == set()

    def test_the_sender_is_never_announced_to(self) -> None:
        # "Uday, can you look?" sent by Uday — a model will occasionally
        # name them, and their own phone should not announce it.
        assert addressed_in_group(
            addressed=["Uday", "Priya"], member_names=MEMBERS, exclude="u1"
        ) == {"u3"}

    def test_several_people_can_be_addressed(self) -> None:
        assert addressed_in_group(addressed=["Uday", "Priya"], member_names=MEMBERS) == {"u1", "u3"}

    def test_a_member_with_no_display_name_cannot_be_matched(self) -> None:
        # Nothing to match on, and matching on an empty string would make
        # every unnamed member an addressee of everything.
        assert addressed_in_group(addressed=[""], member_names={"u9": ""}) == set()


class TestTheLineOnTheLockScreen:
    def test_it_reads_the_way_the_product_says_it_does(self) -> None:
        assert (
            announcement_line(name="Uday", category="meeting", language="en-IN")
            == "Hey Uday, you got a meeting message"
        )

    @pytest.mark.parametrize("category", sorted(ANNOUNCING))
    def test_every_announcing_category_is_grammatical(self, category: str) -> None:
        """The bug a live check caught: "you got a approval message".

        A `{what}` slot with a bare noun in it produces that for two of the
        six, and it is the kind of wrong that survives review and then
        appears somewhere nobody can edit it.
        """
        line = announcement_line(name="Uday", category=category, language="en-IN")
        assert " a a" not in line
        assert " a e" not in line
        assert " a i" not in line
        assert " a o" not in line
        assert " a u" not in line
        assert line.startswith("Hey Uday, you got a") or line.startswith("Hey Uday, you got an")

    def test_it_speaks_the_recipients_language(self) -> None:
        hindi = announcement_line(name="Uday", category="meeting", language="hi-IN")
        telugu = announcement_line(name="Uday", category="meeting", language="te-IN")
        assert "मीटिंग" in hindi
        assert "మీటింగ్" in telugu
        assert hindi != telugu

    def test_the_name_is_always_in_it(self) -> None:
        for language in ("en-IN", "hi-IN", "te-IN"):
            assert "Uday" in announcement_line(name="Uday", category="task", language=language)

    def test_an_unknown_language_falls_back_rather_than_failing(self) -> None:
        """This is the last step before a notification goes out.

        Raising here would lose the notification entirely, which is worse
        than one in the wrong language.
        """
        line = announcement_line(name="Uday", category="task", language="fr-FR")
        assert line == "Hey Uday, you got a task message"

    @pytest.mark.parametrize("missing", [None, "", "   "])
    def test_a_missing_name_becomes_a_greeting(self, missing: str | None) -> None:
        # "Hey , you got a meeting message" is the kind of output somebody
        # screenshots.
        line = announcement_line(name=missing, category="meeting", language="en-IN")
        assert "Hey there," in line
        assert ", ," not in line

    @pytest.mark.parametrize("missing", [None, "", "   "])
    @pytest.mark.parametrize("sender", [None, "Akshay"])
    def test_a_missing_name_leaves_no_dangling_honorific(
        self, missing: str | None, sender: str | None
    ) -> None:
        """Telugu addresses people with a suffix, so it addresses nobody here.

        The stand-in word used to be substituted into the `{name}` slot,
        which works in the two languages whose address is a prefix and
        produced "హలో గారు" — "hello sir" — in the one whose address is not.
        """
        line = announcement_line(name=missing, category="meeting", language="te-IN", sender=sender)
        assert "గారు" not in line, line
        assert "హలో" not in line, line
        # Still a whole sentence, and still about a meeting.
        assert line.startswith("మీకు")
        assert "మీటింగ్" in line
        if sender:
            assert sender in line

    @pytest.mark.parametrize("language", ["en-IN", "hi-IN", "te-IN"])
    @pytest.mark.parametrize("name", [None, "Uday"])
    @pytest.mark.parametrize("sender", [None, "Akshay"])
    def test_no_combination_leaks_an_unfilled_slot(
        self, language: str, name: str | None, sender: str | None
    ) -> None:
        """Four sentences per language means four chances to leave a slot in."""
        line = announcement_line(name=name, category="meeting", language=language, sender=sender)
        for slot in ("{name}", "{what}", "{sender}"):
            assert slot not in line, f"{language} left {slot} in {line!r}"
        # And no gap where a name was meant to go.
        assert ", ," not in line
        assert not line.startswith(", ")

    def test_an_unknown_category_still_produces_a_sentence(self) -> None:
        # Nothing should reach this with a bad category — `normalise_category`
        # runs first — but the lock screen is not the place to find out.
        assert "banana" in announcement_line(name="Uday", category="banana", language="en-IN")


class TestTheBundledClip:
    def test_it_names_a_file_per_category_and_language(self) -> None:
        assert clip_name(category="meeting", language="hi-IN") == "announce_meeting_hi_in"

    def test_it_is_a_legal_android_resource_name(self) -> None:
        """Android raw resources are lower case, no dashes, no dots.

        A name that breaks the rule does not fail at build time in a way
        anybody reads — it fails to resolve at runtime, and the
        notification arrives silent.
        """
        for category in sorted(ANNOUNCING):
            for language in ("en-IN", "hi-IN", "te-IN"):
                name = clip_name(category=category, language=language)
                assert name.islower()
                assert name.replace("_", "").isalnum()

    def test_each_combination_is_distinct(self) -> None:
        names = {
            clip_name(category=category, language=language)
            for category in ANNOUNCING
            for language in ("en-IN", "hi-IN", "te-IN")
        }
        assert len(names) == len(ANNOUNCING) * 3

    def test_an_unknown_language_still_names_a_clip(self) -> None:
        assert clip_name(category="task", language=None) == "announce_task_en_in"


class TestTheCheapGate:
    """What never reaches a model, and — more importantly — what does.

    The asymmetry is the whole design. A message wrongly let through costs
    one short call. A message wrongly skipped is never classified, never
    labelled and never announced, and the row caches that outcome so
    nothing reconsiders it. Every judgement call here goes the expensive
    way.
    """

    @pytest.mark.parametrize(
        "body",
        [
            "ok",
            "Okay",
            "OK!!",
            "k",
            "thanks",
            "Thanks 🙏",
            "thank you",
            "done",
            "noted",
            "got it",
            "hi",
            "hello",
            "good morning",
            "good night",
            "bye",
            "lol",
            "haha",
            "hmm",
        ],
    )
    def test_english_chit_chat_never_reaches_the_model(self, body: str) -> None:
        assert obviously_chit_chat(body) is True

    @pytest.mark.parametrize(
        "body",
        ["ठीक है", "हाँ", "नहीं", "धन्यवाद", "नमस्ते", "అవును", "సరే", "ధన్యవాదాలు"],
    )
    def test_the_other_two_languages_too(self, body: str) -> None:
        """A gate that only knew English would pay for every Hindi "ok".

        The product's three languages are equally likely to carry an
        acknowledgement, and the cheap path has to be cheap in all of them.
        """
        assert obviously_chit_chat(body) is True

    @pytest.mark.parametrize("body", ["👍", "👍👍", "🙏", "😂😂😂", "...", "!!", "  "])
    def test_nothing_but_emoji_or_punctuation(self, body: str) -> None:
        assert obviously_chit_chat(body) is True

    @pytest.mark.parametrize("body", ["ok ok", "yes yes", "ok thanks", "thanks ok"])
    def test_acknowledgements_run_together(self, body: str) -> None:
        assert obviously_chit_chat(body) is True

    def test_a_greeting_glued_to_another_still_costs_a_call(self) -> None:
        """ "hi good morning" is not caught, and that is the right side to err on.

        Catching it would mean adding "morning" on its own to the set —
        and then "evening", answering "when shall we meet?", would be
        skipped. A one-word reply in a scheduling conversation is exactly
        the kind of message that must reach the model, so the rarer
        doubled greeting pays for a call instead.
        """
        assert obviously_chit_chat("hi good morning") is False

    @pytest.mark.parametrize(
        "body",
        [
            # The one that matters most. Every word of "ok" is chit-chat and
            # this message is an instruction; a substring rule would skip
            # both and the invoice would never be announced.
            "ok, send the invoice by 5",
            "ok but can you approve it first",
            "thanks for approving the payment yesterday",
            "done with the login page, what next?",
            "yes the server is down",
            "hi, can we meet at 3?",
            "Can we meet at 3pm today to go over the release?",
            "Uday, can you approve the invoice before 5?",
            "server is down, customers cannot log in",
            "lunch?",
            "Please finish the onboarding doc and send it to me",
            "Happy birthday Priya!! have a great one",
            "Has anyone seen the office keys?",
        ],
    )
    def test_anything_that_could_carry_meaning_goes_to_the_model(self, body: str) -> None:
        """Including things that will turn out to be personal.

        The gate does not decide what a message means — that is the
        model's job. It only recognises the handful that cannot mean
        anything, and "lunch?" and a birthday wish are real sentences that
        deserve a real answer.
        """
        assert obviously_chit_chat(body) is False

    def test_a_long_message_is_never_dismissed(self) -> None:
        """Past the length cap nothing is guessed at.

        "ok" repeated forty times is not a real message, and a rule that
        tried to catch it would be a rule reasoning about long text, which
        is exactly what the model is for.
        """
        assert len("ok " * 20) > CHIT_CHAT_MAX_CHARS
        assert obviously_chit_chat("ok " * 20) is False

    def test_an_empty_message_is_dismissed(self) -> None:
        assert obviously_chit_chat("") is True
        assert obviously_chit_chat("   ") is True

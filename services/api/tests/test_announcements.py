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
    CLASSIFY_SCHEMA,
    addressed_in_group,
    announcement_line,
    announces,
    clip_name,
    normalise_category,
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

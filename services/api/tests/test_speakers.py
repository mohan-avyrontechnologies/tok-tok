"""Which voice is which person.

A transcript can say that two voices are different and cannot say whose they
are. Until now everything downstream guessed: the extraction was handed the
reader's display name and asked whether each action item sounded like theirs,
and when it had no opinion the person holding the phone inherited the task.

So the person says it themselves, and this is what their answer is allowed to
mean. The tests that matter here are the ones about *refusing* — a map filled
in by hand is strong evidence, and the temptation is to let it resolve more
than it honestly can.
"""

from __future__ import annotations

import pytest

from toktok.core.speakers import (
    Voice,
    canonical_label,
    display_name,
    labels_in,
    read_map,
    resolve,
    write_map,
)


class TestWhatCountsAsALabel:
    @pytest.mark.parametrize(
        ("said", "expected"),
        [
            ("Speaker 1", "Speaker 1"),
            ("speaker 2", "Speaker 2"),
            ("SPEAKER  3", "Speaker 3"),
            ("  Speaker 10  ", "Speaker 10"),
            # Zero-padded, which the model does sometimes. One spelling in
            # storage is the whole point of canonicalising.
            ("Speaker 02", "Speaker 2"),
        ],
    )
    def test_the_spellings_a_model_produces_all_land_on_one(
        self, said: str, expected: str
    ) -> None:
        assert canonical_label(said) == expected

    @pytest.mark.parametrize("said", ["Hari", "", None, "the team", "Speaker", "Speaker one"])
    def test_a_name_is_not_a_label(self, said: str | None) -> None:
        # "Speaker one" is deliberately not a label: the transcript parser
        # only recognises digits, so a map keyed on the spelled-out form
        # would key on something no segment can ever carry.
        assert canonical_label(said) is None


class TestTheVoicesInATranscript:
    def test_they_come_back_in_the_order_they_first_speak(self) -> None:
        # Not numeric order. This list is what the screen shows, and the
        # first voice in a conversation is the one somebody is most likely to
        # be identifying.
        segments = [
            {"speaker": "Speaker 2", "start": "00:00", "text": "you first"},
            {"speaker": "Speaker 1", "start": "00:04", "text": "no, you"},
            {"speaker": "Speaker 2", "start": "00:08", "text": "fine"},
        ]
        assert labels_in(segments) == ["Speaker 2", "Speaker 1"]

    def test_a_line_the_parser_could_not_read_is_not_a_voice(self) -> None:
        # The transcript parser writes an empty speaker for lines it cannot
        # match, which is most of a single-speaker recording's prose. Listing
        # those as a voice would put a blank row on the screen.
        segments = [
            {"speaker": "", "start": "", "text": "a line with no speaker"},
            {"speaker": "Speaker 1", "start": "00:02", "text": "a turn"},
            "not a segment at all",
        ]
        assert labels_in(segments) == ["Speaker 1"]

    def test_nothing_in_nothing_out(self) -> None:
        assert labels_in(None) == []
        assert labels_in([]) == []


class TestReadingAndWritingTheMap:
    def test_a_row_written_by_another_version_cannot_break_the_page(self) -> None:
        # This column is read on every recording page. An entry that makes no
        # sense has to degrade to one unnamed voice, because the alternative
        # is a transcript nobody can open.
        voices = read_map(
            {
                "Speaker 1": {"user_id": "usr_abc", "name": "Dinesh"},
                "Speaker 2": "just a string",
                "not a label": {"user_id": "usr_xyz"},
                "Speaker 3": {"user_id": "", "name": "   "},
                "Speaker 4": {"user_id": 42, "name": None},
            }
        )

        assert voices["Speaker 1"] == Voice(user_id="usr_abc", name="Dinesh")
        assert "Speaker 2" not in voices
        assert "not a label" not in voices
        # Present but empty: the key was there, so the shape survives, and
        # nothing about it claims a person.
        assert voices["Speaker 3"].named is False
        assert voices["Speaker 4"].named is False

    def test_writing_drops_the_voices_nobody_named(self) -> None:
        # Otherwise the column fills up with the labels of every recording
        # anybody opened the sheet on and closed again.
        stored = write_map(
            {
                "Speaker 1": Voice(user_id="usr_abc", name="Dinesh"),
                "Speaker 2": Voice(),
                "Speaker 3": Voice(name="the landlord"),
            }
        )

        assert set(stored) == {"Speaker 1", "Speaker 3"}
        assert stored["Speaker 3"] == {"user_id": None, "name": "the landlord"}

    def test_a_name_survives_without_an_account(self) -> None:
        # Somebody who is not in the app was still in the room, and their
        # words still need a name above them.
        assert read_map({"Speaker 2": {"name": "the landlord"}})["Speaker 2"].named

    def test_a_round_trip_keeps_both_halves(self) -> None:
        # `name` is kept alongside `user_id` on purpose: the transcript reads
        # from it, so the page still works if that account is deleted.
        original = {"Speaker 1": {"user_id": "usr_abc", "name": "Dinesh"}}
        assert write_map(read_map(original)) == original


class TestWhatThePageShows:
    def test_a_named_voice_shows_its_name(self) -> None:
        voices = read_map({"Speaker 1": {"user_id": "usr_abc", "name": "Dinesh"}})
        assert display_name("Speaker 1", voices) == "Dinesh"
        # The same voice spelled the way the segment carried it.
        assert display_name("speaker  1", voices) == "Dinesh"

    def test_an_unnamed_voice_shows_the_label(self) -> None:
        # Which is the truth. Nobody has said who was speaking.
        assert display_name("Speaker 2", read_map({})) == "Speaker 2"

    def test_a_person_in_the_app_with_no_name_still_shows_the_label(self) -> None:
        # `user_id` alone is enough to attribute a task and is not something
        # a reader can see. Printing an id above a turn would be worse than
        # printing the label.
        voices = read_map({"Speaker 1": {"user_id": "usr_abc"}})
        assert display_name("Speaker 1", voices) == "Speaker 1"


class TestWhoAnActionItemIsFor:
    def setup_method(self) -> None:
        self.voices = read_map(
            {
                "Speaker 1": {"user_id": "usr_me", "name": "Dinesh"},
                "Speaker 2": {"user_id": "usr_hari", "name": "Hari Prasad"},
            }
        )

    def test_a_label_is_decided_outright(self) -> None:
        # The case this whole feature exists for: the extraction could only
        # say "Speaker 2", and now that means somebody.
        assert resolve("Speaker 2", self.voices) == Voice("usr_hari", "Hari Prasad")

    def test_a_full_name_matches(self) -> None:
        assert resolve("hari prasad", self.voices) == Voice("usr_hari", "Hari Prasad")

    def test_a_first_name_matches_when_only_one_person_has_it(self) -> None:
        assert resolve("Hari", self.voices) == Voice("usr_hari", "Hari Prasad")

    def test_a_first_name_two_people_share_resolves_to_nobody(self) -> None:
        # Two Haris in one meeting. Picking either is a task assigned to
        # somebody who never agreed to it, and "not said" is a screen a
        # person can fix in one tap.
        voices = read_map(
            {
                "Speaker 1": {"user_id": "usr_a", "name": "Hari Prasad"},
                "Speaker 2": {"user_id": "usr_b", "name": "Hari Krishna"},
            }
        )
        assert resolve("Hari", voices) is None

    def test_the_same_name_on_two_voices_resolves_to_nobody(self) -> None:
        voices = read_map(
            {
                "Speaker 1": {"user_id": "usr_a", "name": "Hari"},
                "Speaker 2": {"user_id": "usr_b", "name": "Hari"},
            }
        )
        assert resolve("Hari", voices) is None

    @pytest.mark.parametrize("said", ["I", "me", "we", "నేను", "मैं"])
    def test_first_person_is_not_resolvable_from_here(self, said: str) -> None:
        # "I'll send the deck" refers to whoever was talking at the time, and
        # the action item does not carry which turn it came from. The caller
        # has its own rule for this; what matters is that the map does not
        # invent one.
        assert resolve(said, self.voices) is None

    @pytest.mark.parametrize("said", ["the team", "everyone", "", "   ", None])
    def test_a_group_is_nobody(self, said: str | None) -> None:
        assert resolve(said, self.voices) is None

    def test_a_label_nobody_has_named_resolves_to_nobody(self) -> None:
        # Rather than to an empty Voice, which a caller would have to
        # remember to check. One "we do not know" value, not two.
        assert resolve("Speaker 3", self.voices) is None
        assert resolve("Speaker 1", read_map({"Speaker 1": {}})) is None

    def test_a_stranger_in_the_transcript_resolves_to_nobody(self) -> None:
        # The fall-through that keeps the existing matcher in play: a name
        # nobody mapped is exactly what `_by_name` is for.
        assert resolve("Mohan", self.voices) is None

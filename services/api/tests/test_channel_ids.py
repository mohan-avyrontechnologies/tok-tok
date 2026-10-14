"""The channel ids the server names, against the ones the phone creates.

Android does not complain about a channel id it has never seen. It falls
back to a default, quietly, and the notification arrives silent — which
reads as push being broken rather than misaddressed, and sends whoever is
debugging it to look at Firebase.

This has already cost the project twice. The announcement channels existed
in English only, so every announcement to a Telugu reader was mute. And the
reminder channel's id had to change to v3 to carry a real alarm sound,
because Android freezes a channel's settings at creation — a rename on one
side alone would have silenced every reminder.

Both sides are read rather than restated, so this file cannot become a third
list that agrees with neither.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ALARMS_TS = ROOT / "apps" / "mobile" / "lib" / "alarms.ts"


def _client_channels() -> dict[str, str]:
    """The `CHANNELS` map the phone creates."""
    source = ALARMS_TS.read_text(encoding="utf-8")
    block = re.search(r"export const CHANNELS = \{(.*?)\n\} as const;", source, re.S)
    assert block is not None, "CHANNELS is not exported from alarms.ts"
    return dict(re.findall(r"(\w+):\s*\"([^\"]+)\"", block.group(1)))


def _server_constant(module: str, name: str) -> str:
    source = (ROOT / "services" / "worker" / "toktok_worker" / "tasks" / module).read_text(
        encoding="utf-8"
    )
    match = re.search(rf'^{name} = "([^"]+)"', source, re.M)
    assert match is not None, f"{name} is not defined in {module}"
    return match.group(1)


class TestTheTwoSidesAgree:
    def test_the_reminder_channel(self) -> None:
        assert (
            _server_constant("reminders.py", "REMINDER_CHANNEL") == _client_channels()["reminder"]
        )

    def test_the_silent_reminder_channel(self) -> None:
        # The channel the sweep uses for a phone that rings its own alarm.
        # A mismatch here is the worst of the four: the push would land on a
        # fallback channel and make a sound the app cannot stop, on top of
        # the looping alarm it already started — which is the bug this
        # channel was added to fix, reappearing as a typo.
        assert (
            _server_constant("reminders.py", "REMINDER_SILENT_CHANNEL")
            == _client_channels()["reminderSilent"]
        )

    def test_the_two_reminder_channels_are_different_ids(self) -> None:
        # Stated because the entire point is that they carry different
        # sounds, and Android freezes a channel's sound at creation. One id
        # for both would mean whichever was created first decided, for ever.
        assert _server_constant("reminders.py", "REMINDER_CHANNEL") != _server_constant(
            "reminders.py", "REMINDER_SILENT_CHANNEL"
        )

    def test_the_message_channel(self) -> None:
        assert _server_constant("push.py", "MESSAGE_CHANNEL") == _client_channels()["message"]

    def test_the_private_message_channel(self) -> None:
        # The app lock's "hide messages on the lock screen" option. A
        # mismatch here is worse than silence: the notification would arrive
        # on a fallback channel and show its content on the lock screen,
        # which is exactly what somebody turned the option on to prevent.
        assert (
            _server_constant("push.py", "PRIVATE_MESSAGE_CHANNEL")
            == _client_channels()["privateMessage"]
        )

    def test_the_silent_announcement_channel(self) -> None:
        # One channel where the sounding path needs eighteen, because those
        # ids *are* the clip names and silence has no language. A mismatch
        # here means the announcement lands on a fallback channel and plays
        # the default notification sound while the service also reads the
        # line — the same announcement twice, over itself.
        assert (
            _server_constant("push.py", "ANNOUNCE_SILENT_CHANNEL")
            == _client_channels()["announceSilent"]
        )

    def test_the_obligation_channel(self) -> None:
        assert (
            _server_constant("obligations.py", "OBLIGATION_CHANNEL")
            == _client_channels()["obligation"]
        )


class TestARenamedChannelIsRetired:
    def test_the_old_reminder_ids_are_deleted(self) -> None:
        """A renamed channel leaves its predecessor in the person's settings.

        Android keeps a deleted channel's settings for a while and keeps an
        *un*-deleted one for ever, so an abandoned id sits in the
        notification settings describing a category that no longer sends
        anything. Somebody turning it down would be adjusting a control
        attached to nothing.
        """
        source = ALARMS_TS.read_text(encoding="utf-8")
        retired = re.search(r"const RETIRED_CHANNELS = \[(.*?)\];", source, re.S)
        assert retired is not None
        names = set(re.findall(r'"([^"]+)"', retired.group(1)))
        assert {"reminders", "reminders-v2"} <= names, (
            "an earlier reminder channel is still sitting in people's settings"
        )

    def test_nothing_retired_is_still_in_use(self) -> None:
        # The mistake this prevents is deleting the channel the app is
        # currently sending on, which produces a silent notification on
        # every device that has already created it.
        source = ALARMS_TS.read_text(encoding="utf-8")
        retired = re.search(r"const RETIRED_CHANNELS = \[(.*?)\];", source, re.S)
        assert retired is not None
        names = set(re.findall(r'"([^"]+)"', retired.group(1)))
        assert not (names & set(_client_channels().values()))


class TestTheAlarmSoundExists:
    def test_the_file_the_channel_names_is_there(self) -> None:
        """A sound the build does not contain falls back to the default tone.

        Which is the bug being fixed — a reminder that rang with the system
        notification chime — so it would be a particularly poor one to
        reintroduce by deleting a file.
        """
        source = ALARMS_TS.read_text(encoding="utf-8")
        named = re.search(r'sound: "(reminder_alarm[^"]*)"', source)
        assert named is not None, "the reminder channel no longer names an alarm sound"
        assert (ROOT / "apps" / "mobile" / "assets" / "sounds" / named.group(1)).is_file(), (
            "run scripts/generate_alarm_sound.py"
        )

    def test_the_build_is_told_to_bundle_it(self) -> None:
        # `res/raw` is populated by the expo-notifications plugin's `sounds`
        # list. A file on disk that nothing bundles is a file the phone
        # never sees.
        config = (ROOT / "apps" / "mobile" / "app.config.ts").read_text(encoding="utf-8")
        assert "alarmSounds()" in config
        assert "reminder_alarm.wav" in config

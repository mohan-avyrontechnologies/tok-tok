"""An announcement must never be silent by default.

This is the invariant three separate bugs broke, each in a different place,
and it is worth a test of its own because every one of them was invisible:
the announcement arrived, the banner drew, and no sound came out.

The design that caused it was deliberate and wrong. A phone that reported it
could speak was sent a *silent* notification channel, so the line would not
be said twice — which is correct reasoning given a service that runs, and a
service woken by a data-only push does not reliably run. Samsung's battery
manager drops those for a sleeping app, and Firebase itself demotes
high-priority messages that never produce a visible notification. The silent
channel then did exactly what it was told.

So the rule is now structural: the channel an announcement arrives on always
has a sound, whatever the device claimed about itself. Speech is added on top
by the two things that can be checked at the time — the app while it is open,
and the service when it happens to run.
"""

from __future__ import annotations

from toktok.core.announcements import clip_name


class TestTheChannelAlwaysSounds:
    def test_the_clip_channel_is_named_for_every_announcing_category(self) -> None:
        """What the server puts in the payload, for every case it can send."""
        from toktok.core.announcements import ANNOUNCING

        for category in ANNOUNCING:
            for language in ("en-IN", "hi-IN", "te-IN"):
                channel = clip_name(category=category, language=language)
                # A channel id that is also the bundled asset name. Both
                # halves matter: the phone creates the channel under this id
                # and resolves `res/raw/<id>` as its sound.
                assert channel.startswith("announce_")
                assert channel != "announce-silent-v1"

    def test_the_silent_channel_is_not_reachable_from_a_clip_name(self) -> None:
        """The regression, stated as an invariant.

        `clip_name` is the only thing that names an announcement channel in
        the send path now. If it could ever return the silent channel, the
        bug would be back.
        """
        from toktok.core.announcements import ANNOUNCING

        names = {
            clip_name(category=category, language=language)
            for category in ANNOUNCING
            for language in ("en-IN", "hi-IN", "te-IN", None, "", "xx-YY")
        }
        assert "announce-silent-v1" not in names
        assert all(name for name in names)


class TestTheChimeIsTheOtherAudibleChannel:
    """The rule above, kept, with the sentence taken out of it.

    The clip was audible and said the wrong thing in the wrong voice. A phone
    that could read the whole line aloud got both: a bundled clip saying "you
    got a work message" over the live voice saying the actual sentence, in two
    different voices, because the clip is recorded by a vendor and the line is
    read by the handset.

    So for those phones the sound becomes a half-second chime. The invariant
    is untouched — the channel an announcement arrives on always has a sound,
    and the system plays it whether or not a line of this app's code ever
    runs — and what changes is only what that sound *says*. Nothing, now, on
    purpose: a tone cannot collide with a sentence.
    """

    def test_the_chime_channel_is_not_a_clip_name(self) -> None:
        """Separate ids, because they are separate sounds.

        A chime has no language and no category, which is exactly why there
        is one of it where there are eighteen clips.
        """
        from toktok.core.announcements import ANNOUNCING
        from toktok_worker.tasks.push import ANNOUNCE_CHIME_CHANNEL

        names = {
            clip_name(category=category, language=language)
            for category in ANNOUNCING
            for language in ("en-IN", "hi-IN", "te-IN", None, "", "xx-YY")
        }
        assert ANNOUNCE_CHIME_CHANNEL not in names

    def test_neither_audible_channel_is_the_silent_one(self) -> None:
        """The regression that cost three days, stated over both channels."""
        from toktok_worker.tasks.push import (
            ANNOUNCE_CHIME_CHANNEL,
            ANNOUNCE_SILENT_CHANNEL,
        )

        assert ANNOUNCE_CHIME_CHANNEL != ANNOUNCE_SILENT_CHANNEL

    def test_the_phone_creates_the_channel_the_server_names(self) -> None:
        """Read from both sources, because a mismatch is a silent default.

        Android resolves an unknown channel id to a soundless default, which
        looks exactly like push being broken. The server names this channel
        and the phone creates it, in two codebases, so the two strings are
        checked against each other rather than each against itself.
        """
        from pathlib import Path

        from toktok_worker.tasks.push import ANNOUNCE_CHIME_CHANNEL

        alarms = (
            Path(__file__).resolve().parents[3] / "apps" / "mobile" / "lib" / "alarms.ts"
        ).read_text(encoding="utf-8")
        assert f'announceChime: "{ANNOUNCE_CHIME_CHANNEL}"' in alarms

    def test_the_chime_sound_is_in_the_bundle(self) -> None:
        """And it is a sound the build will actually contain.

        `app.config.ts` copies every `.wav` in `assets/announcements` into
        `res/raw`, so the file existing is the whole of the plumbing — and a
        channel naming a sound the APK does not have falls back to the default
        tone. Still audible, so the guarantee survives; but it would not be
        the sound anybody chose.
        """
        from pathlib import Path

        root = Path(__file__).resolve().parents[3]
        chime = root / "apps" / "mobile" / "assets" / "announcements" / "announce_chime.wav"
        assert chime.exists(), "run scripts/generate_chime.py"
        # Half a second at 24 kHz mono 16-bit is about 26 kB. A file far
        # outside that is a generator that has gone wrong, which is worth
        # catching here rather than on a phone.
        assert 10_000 < chime.stat().st_size < 200_000

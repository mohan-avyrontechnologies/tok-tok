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

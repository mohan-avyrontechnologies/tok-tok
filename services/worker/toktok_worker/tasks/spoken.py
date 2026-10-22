"""Saying something out loud on a phone, wherever it comes from.

## Why this is its own module

Speech was a property of chat. The announcement path built the line, chose
the channel, sent a visible notification and then sent a second, data-only
push that wakes the native speaker — and all of that lived inside
`push_message`, reachable only by a message.

Which meant a place reminder that fires as you leave the house could not
speak, in a product whose whole promise is that it tells you things out loud.
Items that need it: tasks, reminders, and the ledger when it arrives. Three
more callers, and the alternative to a shared home was three copies of a
sequence that has been wrong in three different ways already — a silent
channel that shipped silence, an unwrapped envelope that reached nothing, and
a failure that deleted the device's registration.

So the two decisions that have cost the most are made here, once:

- **which channel carries the sound**, because a channel's settings freeze at
  creation and the system plays it whether or not this app can run;
- **what a failure of the spoken half may cost**, which is nothing.

## What it does not do

It does not decide *whether* to speak. That is a product question with a
different answer per caller — a person's announcement switch, an obligation's
importance, whether a reminder rings its own alarm — and the callers know it.
"""

from __future__ import annotations

from dataclasses import dataclass

from toktok.logging import get_logger
from toktok.providers.interfaces import PushProvider

log = get_logger(__name__)

#: Half a second of chime, for a phone that will read the line aloud itself.
#:
#: Created by `CHANNELS.announceChime` in `lib/alarms.ts`, and the sound is a
#: build resource — so this channel's audio arrives with an APK rather than
#: over the air.
#:
#: Why a tone and not words: the bundled spoken clips say "you got a work
#: message" in a vendor voice, and a phone that *also* speaks the line played
#: both at once, two different people saying the same thing. A tone has
#: nothing to collide with. It still guarantees audibility, because the
#: system plays a channel's sound whether or not a line of this app's code
#: ever runs — which is the property the one design that dropped it
#: (a silent channel plus a service that speaks) gave away, and shipped as
#: silence.
CHIME_CHANNEL = "announce-chime-v1"

#: How long Firebase should hold the spoken half before dropping it.
#:
#: A deferred speak push arriving four minutes late has the phone announce
#: something the person has already dealt with, which is worse than not
#: announcing it.
SPEAK_TTL_SECONDS = 60


@dataclass(frozen=True)
class Spoken:
    """One sentence to be said on one person's phones."""

    #: What to say. Already in the right language, already naming whoever it
    #: is about — built on the server because it has to exist before the push
    #: leaves, for a phone that may be asleep.
    line: str
    language: str | None
    #: A bundled recording for the native speaker to fall back to when the
    #: engine has no voice for this language. None when there is no clip for
    #: this kind of alert, which is the case for everything except chat
    #: announcements — a clip has to be recorded in advance.
    clip: str | None = None


def channel_for(*, speaks: bool, audible_channel: str) -> str:
    """Which channel carries the sound.

    The chime when the phone will speak the line itself, because the words
    would otherwise arrive twice. The caller's own audible channel when it
    will not — and that channel is never silent: an announcement that is
    silent *by default* is the bug this project spent three days on.
    """
    return CHIME_CHANNEL if speaks else audible_channel


async def send_spoken_push(
    provider: PushProvider,
    *,
    tokens: list[str],
    spoken: Spoken,
    data: dict[str, str],
) -> int:
    """Wake the native speaker. Returns how many phones took it.

    ## This message is unreliable by design, and that is accounted for

    It is data-only, because Firebase hands a `notification` message to an
    app's own service **only while that app is in the foreground** — killed or
    backgrounded, the tray draws it and no app code runs, which is exactly the
    case speaking aloud exists for. A data-only message always reaches the
    service and draws nothing by itself.

    The cost is dependability. Firebase reduces an app's high-priority quota
    when its high-priority messages do not produce a visible notification, and
    this one never does; Samsung's battery manager drops them for a sleeping
    app. So this is an *upgrade* on a notification that is already audible,
    never the thing audibility depends on.

    ## Its failures cost nothing

    Deliberately returns a count and reports no invalid tokens. Feeding this
    call's rejections to the pruner meant the least reliable thing in the
    system could delete the registration that every *visible* notification
    depends on — and for weeks it did: one announcement arrived, the next had
    no device to go to.
    """
    if not tokens:
        return 0

    result = await provider.send(
        tokens=tokens,
        # Not meant to be seen. A title or body here would have Firebase
        # route it to the tray and draw a second, blank notification beside
        # the real one.
        title="",
        body="",
        data={
            **data,
            "speak": "1",
            "announce_line": spoken.line,
            "announce_language": spoken.language or "",
            "announce_clip": spoken.clip or "",
            # The sound that arrived with this was a chime, so the speaker
            # must not duck it and must start after it rather than over it.
            # Sent rather than inferred on the phone, because the server is
            # what chose the channel.
            "announce_chime": "1",
        },
        channel=None,
        tag=None,
        data_only=True,
        ttl_seconds=SPEAK_TTL_SECONDS,
    )
    return len(result.delivered)

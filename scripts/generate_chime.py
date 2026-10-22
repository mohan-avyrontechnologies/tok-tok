"""Record the half-second chime that precedes a spoken announcement.

    uv run python scripts/generate_chime.py

Needs no vendor and no key: a chime is not speech, so a synthesiser is the
wrong tool for it. Two tones and an envelope, written here so the file is
reproducible from the code that describes it rather than being an opaque
binary somebody once downloaded.

## Why a chime exists at all

A phone that can read the whole line aloud used to be sent the spoken clip
*as well*, because the clip is what guarantees audibility — the notification's
own sound plays whether or not any of this app can run. The result was both
at once: a bundled male clip saying "You got a work message" over a live
female voice saying the actual sentence, two different people talking over
each other.

The fix is not to drop one. The clip is the only thing that cannot fail, and
the spoken line is the only thing that says anything useful. So the
guarantee becomes a tone instead of a sentence: the chime says *something
arrived and it is for you*, and the voice that follows says what. If the
speech never runs — Doze, a killed process, an engine with no voice for the
language — the chime has already played and the person knows to look.

## Why half a second

Long enough to be heard across a room, short enough that the spoken line
starting afterwards reads as one event rather than two. The lead silence is
shorter than the spoken clips' 500ms for a reason worth stating: Android
starts a notification's sound while the speaker is still leaving its
low-power state, and the clips lose their first word to it — but a clipped
word is information lost, while a clipped tone is still a tone. 150ms is
enough that the attack is intact without delaying the whole event.
"""

from __future__ import annotations

import math
import struct
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: Beside the spoken clips, because `app.config.ts` copies every `.wav` in
#: that directory into `res/raw` — so a new sound needs no plumbing, only a
#: file. And a new APK: a notification sound is a build resource.
OUT = ROOT / "apps" / "mobile" / "assets" / "announcements" / "announce_chime.wav"

#: The same 24 kHz, mono, 16-bit the spoken clips are, so nothing downstream
#: has to guess at a second format.
RATE = 24_000
WIDTH = 2
CHANNELS = 1

#: A rising fourth: C6 then F6.
#:
#: Rising rather than falling because a falling pair reads as dismissal — the
#: sound a device makes when something is finished or refused — and this one
#: is announcing that a message wants attention. A fourth rather than an
#: octave because two notes far apart sound like two events.
FIRST_HZ = 1046.5
SECOND_HZ = 1396.9

LEAD_MS = 150
FIRST_MS = 140
SECOND_MS = 260


def tone(frequency: float, milliseconds: int, *, peak: float = 0.5) -> list[float]:
    """One struck note: fast attack, exponential decay, a little harmonic.

    The attack is 8ms rather than instant because a waveform that starts at
    full amplitude clicks, and a click at the start of every notification is
    the kind of detail that makes a sound feel cheap.

    The second harmonic at a fifth of the amplitude is what stops it sounding
    like a test tone. A real bell has many; one is enough to suggest it.
    """
    samples = int(RATE * milliseconds / 1000)
    attack = int(RATE * 0.008)
    out: list[float] = []
    for index in range(samples):
        t = index / RATE
        # Exponential decay, reaching about a tenth by the end of the note.
        decay = math.exp(-t * (2300 / milliseconds))
        envelope = decay * (min(index / attack, 1.0) if attack else 1.0)
        value = math.sin(2 * math.pi * frequency * t)
        value += 0.2 * math.sin(4 * math.pi * frequency * t)
        out.append(peak * envelope * value)
    return out


def chime() -> bytes:
    """The whole sound, as a WAV.

    The two notes overlap by the length of the first one's tail rather than
    being laid end to end, which is what makes it one chime instead of two
    beeps.
    """
    silence = [0.0] * int(RATE * LEAD_MS / 1000)
    first = tone(FIRST_HZ, FIRST_MS + SECOND_MS)
    second = tone(SECOND_HZ, SECOND_MS, peak=0.55)

    # The second note starts where the first has decayed enough to leave room.
    offset = int(RATE * FIRST_MS / 1000)
    mixed = list(first)
    for index, value in enumerate(second):
        position = offset + index
        if position < len(mixed):
            mixed[position] += value
        else:
            mixed.append(value)

    frames = bytearray()
    for value in silence + mixed:
        # Clamped, because two overlapping notes can exceed one on their own
        # and a wrapped sample is an audible crack.
        clamped = max(-1.0, min(1.0, value))
        frames += struct.pack("<h", int(clamped * 32_767))

    out = bytearray()
    with wave.open(_Sink(out), "wb") as wav:  # type: ignore[arg-type]
        wav.setnchannels(CHANNELS)
        wav.setsampwidth(WIDTH)
        wav.setframerate(RATE)
        wav.writeframes(bytes(frames))
    return bytes(out)


class _Sink:
    """A file-like that collects bytes, so `wave` can write to memory."""

    def __init__(self, into: bytearray) -> None:
        self._into = into

    def write(self, data: bytes) -> int:
        self._into += data
        return len(data)

    def seek(self, *_: object, **__: object) -> int:  # pragma: no cover
        # `wave` seeks back to patch the header length on close. Collecting
        # into a buffer means there is nothing to patch — the header it wrote
        # first is already correct, because every length is known up front.
        return 0

    def tell(self) -> int:
        return len(self._into)

    def flush(self) -> None:  # pragma: no cover
        return None

    def close(self) -> None:  # pragma: no cover
        return None


def main() -> int:
    audio = chime()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(audio)
    duration = (len(audio) - 44) / (RATE * WIDTH * CHANNELS)
    print(  # noqa: T201
        f"{OUT.relative_to(ROOT)}  ({len(audio):,} bytes, {duration:.2f}s, "
        f"{RATE} Hz mono)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

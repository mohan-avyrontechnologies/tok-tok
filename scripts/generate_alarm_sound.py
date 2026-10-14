"""Synthesise the reminder alarm, so a reminder sounds like an alarm.

    uv run python scripts/generate_alarm_sound.py

Writes `apps/mobile/assets/sounds/reminder_alarm.wav`, which the
`expo-notifications` plugin copies into `res/raw` at build time. The output
is committed: a notification sound has to be a resource the build already
contains, because the system plays it whether or not the app can run.

## Why this is generated rather than downloaded

Every alarm tone worth having is somebody's copyright, and a project that
quietly ships one found on the internet has a licensing problem it does not
know about yet. A pure tone has no such question, costs nothing, and is the
sound people already associate with an alarm clock — the association is with
the *pattern*, not with any particular recording.

## The shape of it, and why

Two short beeps then a gap, repeating — the cadence of every clock alarm
anybody has woken up to. Deliberately not a continuous tone, which the ear
stops registering after a few seconds, and not a melody, which reads as a
ringtone and invites being ignored.

**880 Hz.** High enough to cut through a pocket and a duvet, low enough not
to be painful at the alarm stream's volume, and comfortably inside what a
phone speaker reproduces. Lower than about 500 Hz, small speakers simply do
not move enough air.

**Sixty seconds.** Android plays a channel's sound once, in full —
`FLAG_INSISTENT`, which loops it until dismissed, is not reachable through
`expo-notifications`. So the file's own length *is* the ring duration.

Thirty was the previous value and the reasoning for it was "long enough to
wake somebody, short enough that a reminder nobody is there for stops". The
first half turned out to matter more than the second: thirty seconds is one
snooze-button's worth of sleep, and a reminder that stops before anybody
reaches the phone is indistinguishable from one that never rang. Sixty is
the asked-for floor.

What makes the second half tolerable is that the length is no longer the
only way it stops — on Done or Snooze it should stop immediately. That is
*not* reachable from here: a channel sound is played by the system and the
app has no handle on it. See `apps/mobile/lib/alarms.ts` for what it would
take.

It is also loopable — the last cycle ends in silence, so a native
implementation that does loop it will not click.

**Fades on every beep.** A tone that starts at full amplitude on a non-zero
sample is a click, and a minute of clicking is unpleasant in a way nobody
can name but everybody notices.
"""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "apps" / "mobile" / "assets" / "sounds"
NAME = "reminder_alarm.wav"

#: 22.05 kHz is twice what an 880 Hz tone needs and halves the file. A pure
#: tone has nothing above its own harmonics to lose.
SAMPLE_RATE = 22_050

#: Total length. See the module docstring: this is the ring duration, and
#: sixty seconds is a floor somebody asked for rather than a tuned value.
SECONDS = 60.0

TONE_HZ = 880.0
#: One cycle: beep, gap, beep, longer gap. 1.3s, so ~46 cycles in 60s.
BEEP = 0.22
SHORT_GAP = 0.16
LONG_GAP = 0.70

#: Below full scale, so the alarm stream's own volume is what decides how
#: loud this is. A file normalised to 0 dB leaves the person no headroom and
#: clips on small speakers.
PEAK = 0.72

#: Each beep ramps in and out over this. Shorter and it clicks; longer and
#: the beep loses its edge.
FADE = 0.012


def _beep(samples: list[float], seconds: float) -> None:
    count = int(seconds * SAMPLE_RATE)
    fade = max(1, int(FADE * SAMPLE_RATE))
    for i in range(count):
        # Linear ramp at both ends. Enough to remove the click; a cosine
        # window would be smoother and is not audibly different at 12ms.
        envelope = min(1.0, i / fade, (count - i) / fade)
        samples.append(PEAK * envelope * math.sin(2 * math.pi * TONE_HZ * i / SAMPLE_RATE))


def _silence(samples: list[float], seconds: float) -> None:
    samples.extend([0.0] * int(seconds * SAMPLE_RATE))


def build() -> list[float]:
    samples: list[float] = []
    cycle = BEEP + SHORT_GAP + BEEP + LONG_GAP
    while len(samples) / SAMPLE_RATE + cycle <= SECONDS:
        _beep(samples, BEEP)
        _silence(samples, SHORT_GAP)
        _beep(samples, BEEP)
        _silence(samples, LONG_GAP)
    # Pad to the full length with silence, so the file ends quiet and loops
    # without a click.
    _silence(samples, SECONDS - len(samples) / SAMPLE_RATE)
    return samples


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / NAME
    samples = build()

    with wave.open(str(path), "w") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(
            b"".join(struct.pack("<h", int(max(-1.0, min(1.0, s)) * 32767)) for s in samples)
        )

    size_kb = path.stat().st_size / 1024
    print(f"wrote {path} ({len(samples) / SAMPLE_RATE:.1f}s, {size_kb:.0f} KB)")  # noqa: T201
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

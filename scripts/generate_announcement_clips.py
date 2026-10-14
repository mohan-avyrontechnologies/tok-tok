"""Record the spoken announcements once, so a closed app can play them.

Eighteen clips: six announcing categories in three languages. Run when the
wording changes or a language is added, not as part of a build — the output
is committed and bundled into the APK, because a notification arriving
while the app is killed has to play something the phone already has.

    uv run python scripts/generate_announcement_clips.py

Needs a real TTS driver and its key. With the stub it writes nothing and
says so, rather than producing eighteen files of silence that would ship
and fail quietly on a phone.

## Why this exists at all

A phone with the app open speaks the full line, name included, with live
TTS. A phone with the app closed cannot: a data push to a killed Android
app cannot reliably start a process, play audio and finish before the
system stops it, and the approaches that try are what Doze and OEM
task-killers exist to defeat. So the sound is the notification's own, which
the system plays whether or not the app can run — and a notification sound
must be a resource the build already contains.

The cost is the name. A clip recorded before any message exists cannot say
"Uday", so a closed phone says "You got a meeting message". That is the
trade: a line that always plays and never personalises, against one that
personalises and often does not play.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "api"))

# The lines being recorded are Devanagari and Telugu, and a Windows console
# is cp1252 by default — printing one raises before any of the work is
# reported. Reconfiguring here rather than asking whoever runs this to set
# PYTHONIOENCODING first.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from toktok.config import get_settings  # noqa: E402
from toktok.core.announcements import ANNOUNCING, clip_line, clip_name  # noqa: E402
from toktok.core.languages import DEFAULT_LANGUAGE, REGISTRY  # noqa: E402
from toktok.providers.registry import get_tts_provider  # noqa: E402

#: Where the app looks for them.
#:
#: `assets/announcements/` rather than the Android raw directory, because
#: this project never runs `expo prebuild` — the native project is generated
#: and is gitignored. The config plugin that copies these into
#: `res/raw` runs at build time; see `app.config.ts`.
OUT = ROOT / "apps" / "mobile" / "assets" / "announcements"

#: How fast to read them, where 1.0 is the model's own speed.
#:
#: The same 0.82 the live path uses — `rate` in `apps/mobile/lib/announce.ts`
#: and `utterance.rate` in `apps/web/lib/announce.ts`. The number is kept the
#: same deliberately: a person hears the live line when the app is open and
#: the clip when it is closed, and the two arriving at different speeds reads
#: as one of them being broken.
#:
#: Slower than conversational because of where these are heard. An
#: announcement is for somebody who is not looking at their phone, often
#: across a room, and a clip gets one pass — there is no asking it again.
PACE = 0.82


async def main() -> int:
    settings = get_settings()
    if settings.tts_driver == "stub":
        print("TOKTOK_TTS_DRIVER is 'stub'. Set a real driver and key first.")  # noqa: T201
        print("Eighteen files of silence would ship and fail quietly on a phone.")  # noqa: T201
        return 1

    OUT.mkdir(parents=True, exist_ok=True)
    written = 0
    failed: list[str] = []

    for tag in REGISTRY:
        provider = get_tts_provider(tag)
        for category in sorted(ANNOUNCING):
            name = clip_name(category=category, language=tag)
            text = clip_line(category=category, language=tag)
            try:
                speech = await provider.synthesize(text, language=tag, pace=PACE)
            except Exception as exc:
                failed.append(f"{name}: {type(exc).__name__}")
                continue

            # The extension the provider actually produced, not an assumed
            # one. Android resolves a channel sound by resource name and the
            # file has to be something it can decode.
            suffix = {"audio/wav": ".wav", "audio/mpeg": ".mp3"}.get(provider.mime_type, ".wav")
            path = OUT / f"{name}{suffix}"
            path.write_bytes(speech.audio)
            written += 1
            print(  # noqa: T201
                f"  {path.relative_to(ROOT)}  ({len(speech.audio):,} bytes)  pace={PACE}  {text}"
            )

    print(f"\n{written} written to {OUT.relative_to(ROOT)}")  # noqa: T201
    if failed:
        print(f"{len(failed)} failed:")  # noqa: T201
        for line in failed:
            print(f"  {line}")  # noqa: T201
        # A partial set is worse than none: the categories that recorded
        # would speak and the rest would fall back to the default sound,
        # which reads as the feature working intermittently.
        return 1
    if written != len(ANNOUNCING) * len(REGISTRY):
        print(f"expected {len(ANNOUNCING) * len(REGISTRY)}")  # noqa: T201
        return 1
    print(f"default language is {DEFAULT_LANGUAGE}")  # noqa: T201
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

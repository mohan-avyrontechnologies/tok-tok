"""Which voice is which person.

Diarisation produces `Speaker 1` and `Speaker 2`. That is an honest answer to
the question it can answer — these two stretches of audio are different
voices — and it is not an answer to the one the product needs: whose voices.
Everything downstream had to guess, and the guess was made by asking a model
whether each action item sounded like it was for the person whose display
name it had been handed.

So a person can now say it themselves, once per recording, and this module is
what their answer means. Pure functions over the stored map and the strings
the extraction produced; no database, no model call, and no opinion about
what to do with the result.

The rules here are deliberately narrow. A map a person filled in by hand is
strong evidence and a name in a transcript is weak evidence, so this will
resolve a name only when the match is unambiguous and will otherwise return
nothing and let the caller fall back. Returning the wrong person is worse
than returning nobody: nobody shows as "not said" on a screen, and the wrong
person is a task assigned to somebody who never agreed to it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

#: `Speaker 1`, `speaker  2`, `SPEAKER 3` — the forms the transcript parser
#: already accepts, since this has to agree with it about what a label is.
_LABEL = re.compile(r"^\s*speaker\s*(\d{1,3})\s*$", re.IGNORECASE)

#: First person, in the languages the app is used in. A `who` of "I" or
#: "నేను" is the speaker of that turn, which this module cannot know — the
#: caller handles it, and these are listed so it can agree with
#: `canonical_label` about what is *not* a name.
SELF_WORDS = frozenset(
    {
        "i",
        "me",
        "myself",
        "we",
        "us",
        "naa",
        "nenu",
        "నేను",
        "మేము",
        "मैं",
        "हम",
    }
)


@dataclass(frozen=True)
class Voice:
    """Who a label belongs to.

    Both fields optional and at least one meaningful, which is what lets this
    carry the three cases that actually occur: somebody in the app (both), a
    person who is not (`name` alone), and a voice somebody has not got round
    to naming (neither, stored as a cleared entry).
    """

    user_id: str | None = None
    name: str | None = None

    @property
    def named(self) -> bool:
        return bool(self.name or self.user_id)


def canonical_label(text: str | None) -> str | None:
    """`speaker  2` → `Speaker 2`, anything else → None.

    The map is keyed by the label as the transcript wrote it, and the
    transcript is written by a model that is consistent about the words and
    not about the spacing. Canonicalising on the way in and on every lookup
    means one spelling in storage.
    """
    if not text:
        return None
    found = _LABEL.match(text)
    return f"Speaker {int(found.group(1))}" if found else None


def labels_in(segments: list[Any] | None) -> list[str]:
    """The distinct voices in a transcript, in the order they first speak.

    First-spoken order rather than numeric, because this is what the screen
    lists and the first voice in a conversation is the one somebody is most
    likely to be identifying. Lines the parser could not read carry an empty
    speaker and are skipped — they are not a voice, they are a line of prose.
    """
    seen: list[str] = []
    for segment in segments or []:
        if not isinstance(segment, dict):
            continue
        label = canonical_label(segment.get("speaker"))
        if label and label not in seen:
            seen.append(label)
    return seen


def read_map(raw: dict[str, Any] | None) -> dict[str, Voice]:
    """The stored JSONB as something with fields.

    Tolerant on purpose. This column is read on every recording page, and a
    row written by an older or newer version of the app must not be able to
    break the page — an entry that makes no sense is one unnamed voice, not
    an error.
    """
    voices: dict[str, Voice] = {}
    for key, value in (raw or {}).items():
        label = canonical_label(key)
        if not label or not isinstance(value, dict):
            continue
        user_id = value.get("user_id")
        name = value.get("name")
        voices[label] = Voice(
            user_id=str(user_id) if isinstance(user_id, str) and user_id.strip() else None,
            name=str(name).strip() if isinstance(name, str) and name.strip() else None,
        )
    return voices


def write_map(voices: dict[str, Voice]) -> dict[str, Any]:
    """Back to JSONB, dropping the voices nobody named.

    An entry with neither a person nor a name says exactly what an absent key
    says, and keeping it would mean the column slowly filled with the labels
    of every recording anybody opened the sheet on.
    """
    return {
        label: {"user_id": voice.user_id, "name": voice.name}
        for label, voice in sorted(voices.items())
        if voice.named
    }


def display_name(label: str | None, voices: dict[str, Voice]) -> str:
    """What to print above a turn in the transcript.

    Falls back to the label, which is the truth when nobody has said who was
    speaking. Never falls back to nothing: a transcript with unlabelled turns
    is unreadable in a different way.
    """
    canonical = canonical_label(label)
    if canonical is None:
        return (label or "").strip()
    voice = voices.get(canonical)
    return voice.name if voice and voice.name else canonical


def _comparable(text: str) -> str:
    return " ".join(text.split()).casefold()


def resolve(who: str | None, voices: dict[str, Voice]) -> Voice | None:
    """Who the extraction's `who` refers to, if this map settles it.

    `who` is free text from a transcript and arrives in three forms. A label
    — "Speaker 2" — which is the case this module exists for and is decided
    outright. A name, which is matched against the names in the map. Or a
    first-person word, which refers to whoever was talking at the time and is
    not resolvable from here at all.

    Name matching is exact on the whole name, then on the first word when
    exactly one voice matches it. "Hari" finds "Hari Prasad"; it does not
    find anybody when two Haris were in the room, and "the team" finds
    nobody. Returns None rather than a best guess — the caller has a weaker
    but broader matcher to fall back to, and it is better placed to decide
    what nothing means.
    """
    if not who or not who.strip():
        return None

    label = canonical_label(who)
    if label is not None:
        voice = voices.get(label)
        return voice if voice and voice.named else None

    wanted = _comparable(who)
    if wanted in SELF_WORDS:
        return None

    named = [voice for voice in voices.values() if voice.name]
    exact = [voice for voice in named if _comparable(voice.name or "") == wanted]
    if len(exact) == 1:
        return exact[0]
    if exact:
        # Two voices in one recording mapped to the same name. Somebody did
        # that deliberately or by mistake; either way this cannot say which.
        return None

    first = wanted.split(" ")[0]
    partial = [voice for voice in named if _comparable(voice.name or "").split(" ")[0] == first]
    return partial[0] if len(partial) == 1 else None

"""Pulling the routing instruction out of what was said.

A transcript contains two things tangled together: the message, and who it is
for. "Hey Abhilash, today you need to finish the login logic. Send this to
Abhilash and Uday." — the last sentence is an instruction to the app, not part
of the message, and delivering it verbatim would look ridiculous.

Real extraction is Claude's job, with a schema it must fill. What lives here
is the **rule-based fallback**, used when no model is configured. It is
deliberately conservative: it recognises a small set of explicit routing
phrases and gives up otherwise, because an extractor that guesses produces
exactly the confident-but-wrong behaviour this feature cannot afford.

Pure functions, so the patterns can be tested against transcripts without a
model, a network or a database.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

Intent = Literal["send_message", "unknown"]

# Routing clauses, most explicit first. Each captures the recipient list in
# group "names". Anchored to the end because the instruction is nearly always
# the last thing said — people finish the message, then say where it goes.
_ROUTING_PATTERNS: tuple[re.Pattern[str], ...] = (
    # English
    re.compile(
        r"(?:^|[.!?,]\s*)(?:please\s+)?(?:send|forward|share)\s+(?:this|it|that)?\s*"
        r"(?:message\s+)?to\s+(?P<names>.+?)\s*[.!?]*\s*$",
        re.IGNORECASE | re.DOTALL,
    ),
    re.compile(
        r"(?:^|[.!?,]\s*)(?:please\s+)?(?:tell|message|text|ping)\s+(?P<names>.+?)\s*[.!?]*\s*$",
        re.IGNORECASE | re.DOTALL,
    ),
    # Hindi, romanised and in Devanagari: "... Abhilash ko bhejo"
    re.compile(
        r"(?:^|[.!?,]\s*)(?P<names>[^.!?]+?)\s+(?:ko|को)\s+(?:bhejo|bhej\s*do|भेजो|भेज\s*दो)\s*[.!?]*\s*$",
        re.IGNORECASE | re.DOTALL,
    ),
    # Telugu, romanised and in script: "... Abhilash ki pampu"
    re.compile(
        r"(?:^|[.!?,]\s*)(?P<names>[^.!?]+?)\s+(?:ki|కి)\s+(?:pampu|pampandi|పంపు|పంపండి)\s*[.!?]*\s*$",
        re.IGNORECASE | re.DOTALL,
    ),
)

# How a list of people is joined, across the launch languages.
_NAME_SEPARATORS = re.compile(
    r"\s*(?:,|&|\band\b|\bund\b|\bmariyu\b|\bమరియు\b|\baur\b|\bऔर\b)\s*",
    re.IGNORECASE,
)

# Words that trail a recipient list without being part of a name.
_TRAILING_NOISE = frozenset({"please", "also", "too", "as well", "ok", "okay", "thanks"})

# A recipient list longer than this is almost certainly a mis-parse that has
# swallowed the message.
MAX_RECIPIENTS = 8
MAX_NAME_WORDS = 4


@dataclass(frozen=True, slots=True)
class VoiceIntent:
    """What the speaker asked for."""

    intent: Intent
    # Names as spoken. Resolving them to people is the resolver's job; this
    # layer must not guess at identity.
    recipients: tuple[str, ...] = ()
    # The transcript with the routing instruction removed.
    message_body: str = ""
    language: str = "en-IN"
    # Why extraction landed where it did, for the audit record.
    reason: str = ""
    signals: dict[str, str] = field(default_factory=dict)


def split_names(raw: str) -> tuple[str, ...]:
    """Split "Abhilash, Uday and Priya" into three names."""
    parts = [part.strip(" .!?,") for part in _NAME_SEPARATORS.split(raw)]
    names: list[str] = []
    for part in parts:
        cleaned = part.strip()
        if not cleaned or cleaned.casefold() in _TRAILING_NOISE:
            continue
        # A "name" of six words is a sentence that the pattern swallowed.
        if len(cleaned.split()) > MAX_NAME_WORDS:
            continue
        if cleaned not in names:
            names.append(cleaned)
    return tuple(names[:MAX_RECIPIENTS])


def extract(transcript: str, *, language: str = "en-IN") -> VoiceIntent:
    """Find the routing instruction, or decline.

    Declining is a normal outcome, not a failure: a voice note with no
    instruction in it is just a voice note, and the composer will ask who it
    is for.
    """
    text = (transcript or "").strip()
    if not text:
        return VoiceIntent(intent="unknown", language=language, reason="nothing was said")

    for index, pattern in enumerate(_ROUTING_PATTERNS):
        match = pattern.search(text)
        if not match:
            continue

        names = split_names(match.group("names"))
        if not names:
            continue

        # Everything before the instruction is the message. If the speaker
        # gave only an instruction, the message is empty and the caller
        # decides what to do about that.
        body = text[: match.start()].strip(" .!?,\n")

        return VoiceIntent(
            intent="send_message",
            recipients=names,
            message_body=body,
            language=language,
            reason=f"matched routing pattern {index + 1}",
            signals={"pattern": str(index + 1), "raw_names": match.group("names").strip()},
        )

    return VoiceIntent(
        intent="unknown",
        message_body=text,
        language=language,
        reason="no routing instruction found",
    )


# The schema handed to a model when one is configured. Kept beside the rules
# it replaces so the two cannot describe different shapes.
INTENT_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "intent": {
            "type": "string",
            "enum": ["send_message", "unknown"],
            "description": "send_message only when the speaker named who it is for.",
        },
        "recipients": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Names exactly as spoken, in any script. Do not correct spelling, "
                "do not guess at who they are, and do not invent a recipient the "
                "speaker did not name."
            ),
        },
        "message_body": {
            "type": "string",
            "description": (
                "The transcript with the routing instruction removed, and nothing "
                "else changed. Keep the speaker's own words and language."
            ),
        },
        "language": {"type": "string", "description": "BCP-47 tag of the speech."},
    },
    "required": ["intent", "recipients", "message_body", "language"],
}

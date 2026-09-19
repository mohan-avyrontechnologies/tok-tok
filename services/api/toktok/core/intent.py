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


@dataclass(frozen=True, slots=True)
class _RoutingClause:
    """One way of saying who a message is for.

    ``body`` records which side of the instruction the message sits on.
    English has both shapes and they are not interchangeable: "send this to
    Abhilash" puts the message first, "tell Abhilash that ..." puts it last.
    Reading the second as though it were the first makes the whole sentence
    part of the name, which is how "tell Abhilash that the login logic needs
    finishing" ends up addressed to nobody at all.
    """

    pattern: re.Pattern[str]
    body: Literal["before", "after"]


_FLAGS = re.IGNORECASE | re.DOTALL

# Sentence punctuation, across the launch languages rather than just English.
#
# Hindi and Telugu end a sentence with the danda (।), not a full stop. Writing
# "Abhilash को भेजो।" is the ordinary way to say it, so an ASCII-only [.!?]
# gets this wrong twice over: the trailing clauses stop matching at all, and a
# danda *between* two sentences stops reading as a boundary — which lets the
# sentence before it be swallowed into the name, the exact failure _NAME_LIST
# below exists to prevent. The double danda (॥) is rarer but costs nothing.
_DANDA = "।॥"

# Ends a sentence.
_STOP = rf"[.!?{_DANDA}]"
# Ends a sentence, or merely separates clauses within one.
_STOP_OR_COMMA = rf"[.!?,{_DANDA}]"
# For str.strip() rather than a regex: the same marks, plus whitespace.
_EDGE = f" .!?,\n{_DANDA}"

_WORD = rf"[^\s,.!?{_DANDA}]+"

# What a recipient list is allowed to look like.
#
# The English clauses are held in place by a keyword — "send this *to* X" —
# so anything after it is the name. The Hindi and Telugu ones are not: the
# postposition comes *after* the name ("Abhilash *ko* bhejo"), which leaves
# nothing marking where the name begins. Without a bound, "kal meeting hai,
# Abhilash ko bhejo" reads the whole sentence as the recipient list, and the
# message the speaker actually dictated is lost.
#
# So: a comma-separated list is only a list of names when every part could be
# one. Two words each — "Priya Sharma" is a name, "kal meeting hai" is a
# sentence. A run with no comma in it is allowed to be longer, because there
# is nothing there to mistake for punctuation between names.
_NAME_LIST = (
    rf"(?:{_WORD}(?:\s+{_WORD})?(?:\s*[,&]\s*{_WORD}(?:\s+{_WORD})?)+"
    rf"|{_WORD}(?:\s+{_WORD}){{0,3}})"
)

# Routing clauses, most explicit first. Each captures the recipient list in
# group "names"; the trailing forms are anchored to the end because that
# instruction is nearly always the last thing said — people finish the
# message, then say where it goes.
#
# The order is load-bearing. An explicit "send this to X" closing a transcript
# is an instruction to the app, and outranks a "tell X that ..." earlier in
# the same breath, which is part of what the speaker is saying.
_ROUTING_PATTERNS: tuple[_RoutingClause, ...] = (
    # English, message first: "... send this to Abhilash and Uday"
    _RoutingClause(
        re.compile(
            rf"(?:^|{_STOP_OR_COMMA}\s*)(?:please\s+)?(?:send|forward|share)\s+(?:this|it|that)?\s*"
            rf"(?:message\s+)?to\s+(?P<names>.+?)\s*{_STOP}*\s*$",
            _FLAGS,
        ),
        body="before",
    ),
    # English, message last: "tell Abhilash that the login logic needs
    # finishing today". The complementiser is required — without one the
    # boundary between the name and the message is a guess, and guessing is
    # the one thing this module must not do.
    _RoutingClause(
        re.compile(
            rf"(?:^|{_STOP}\s*)(?:please\s+)?(?:tell|ask|remind|inform)\s+"
            r"(?P<names>(?:(?!\bthat\b).)+?)\s+that\s+(?P<body>.+?)\s*$",
            _FLAGS,
        ),
        body="after",
    ),
    # English, bare address: "ping Abhilash", "message Uday"
    _RoutingClause(
        re.compile(
            rf"(?:^|{_STOP_OR_COMMA}\s*)(?:please\s+)?(?:tell|message|text|ping)\s+"
            rf"(?P<names>.+?)\s*{_STOP}*\s*$",
            _FLAGS,
        ),
        body="before",
    ),
    # Hindi, romanised and in Devanagari: "... Abhilash ko bhejo"
    _RoutingClause(
        re.compile(
            rf"(?:^|{_STOP_OR_COMMA}\s*)(?P<names>{_NAME_LIST})\s+(?:ko|को)\s+"
            rf"(?:bhejo|bhej\s*do|भेजो|भेज\s*दो)\s*{_STOP}*\s*$",
            _FLAGS,
        ),
        body="before",
    ),
    # Hindi, message last: "Abhilash ko bolo ki kal meeting hai"
    _RoutingClause(
        re.compile(
            rf"(?:^|{_STOP}\s*)(?P<names>{_NAME_LIST})\s+(?:ko|को)\s+"
            r"(?:bolo|kaho|बोलो|कहो)\s+(?:ki|कि)\s+(?P<body>.+?)\s*$",
            _FLAGS,
        ),
        body="after",
    ),
    # Telugu, romanised and in script: "... Abhilash ki pampu"
    _RoutingClause(
        re.compile(
            rf"(?:^|{_STOP_OR_COMMA}\s*)(?P<names>{_NAME_LIST})\s+(?:ki|కి)\s+"
            rf"(?:pampu|pampandi|పంపు|పంపండి)\s*{_STOP}*\s*$",
            _FLAGS,
        ),
        body="before",
    ),
    # Telugu, message last: "Abhilash ki cheppu repu meeting undi"
    _RoutingClause(
        re.compile(
            rf"(?:^|{_STOP}\s*)(?P<names>{_NAME_LIST})\s+(?:ki|ku|కి|కు)\s+"
            r"(?:cheppu|cheppandi|చెప్పు|చెప్పండి)\s+(?P<body>.+?)\s*$",
            _FLAGS,
        ),
        body="after",
    ),
)

# How a list of people is joined, across the launch languages.
#
# The Indic conjunctions are bounded by whitespace rather than by \b, which
# is defined in terms of word characters. "మరియు" ends in a vowel sign — a
# combining mark, which Python does not count as one — so \b finds no
# boundary after it and the conjunction never matches. Two Telugu names
# joined that way then arrive as a single unrecognisable name.
_NAME_SEPARATORS = re.compile(
    r"\s*(?:,|&|\band\b|\bund\b|\bmariyu\b|\baur\b|(?<!\S)(?:మరియు|और)(?!\S))\s*",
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
    parts = [part.strip(_EDGE) for part in _NAME_SEPARATORS.split(raw)]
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

    for index, clause in enumerate(_ROUTING_PATTERNS):
        match = clause.pattern.search(text)
        if not match:
            continue

        names = split_names(match.group("names"))
        if not names:
            continue

        # Whatever came before the instruction is message either way. If the
        # speaker gave only an instruction, the message is empty and the
        # caller decides what to do about that.
        before = text[: match.start()].strip(_EDGE)
        if clause.body == "before":
            body = before
        else:
            # "Standup moved. Tell Abhilash that it starts late." keeps both
            # halves — dropping the first would lose a sentence the speaker
            # said, silently, which is worse than keeping too much.
            after = (match.group("body") or "").strip(_EDGE)
            body = f"{before}. {after}".strip(_EDGE) if before else after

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

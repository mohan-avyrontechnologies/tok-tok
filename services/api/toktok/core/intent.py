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
    # Where the message sits relative to the instruction. "imperative" is
    # "after", plus the rewrite that turns "ask X to do Y" into "Please do Y"
    # — the recipient is being asked, so the message should read as a request
    # to them rather than as a report about them.
    body: Literal["before", "after", "imperative"]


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
# The same boundary, plus a plain run of whitespace — because speech has no
# punctuation. "Hi hello, send to Sharath" typed becomes "Hi hello send to
# Sharath" spoken, and the translation model has no reason to insert the
# comma. Requiring one meant the instruction-last shape matched everything
# except the case voice routing exists for, and the panel answered a clearly
# addressed message with "No recipient was named".
#
# Widening this is safe in a way it would not be in a module that acted on
# its own reading: nothing is sent on the strength of this match. The names
# it captures go to the resolver, and the resolver puts them in front of the
# speaker to confirm. A loose match that grabs the wrong words produces a
# question, not a misdelivered message.
_STOP_COMMA_OR_SPACE = rf"(?:{_STOP_OR_COMMA}|\s)"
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

# A stricter list: capitalised words only.
#
# Needed for the shapes that have no word marking where the name ends —
# "tell Abhilash the login logic needs finishing" gives the parser nothing to
# anchor on, and the general list above would happily swallow "Abhilash the
# login logic". In English a name is capitalised and the rest of the sentence
# is not, which is a weak signal in general and a reliable one here: this
# text came out of a translation model, which capitalises properly.
#
# Case-sensitive, so it is used with patterns that do not set IGNORECASE.
_PROPER = r"[A-Z][^\s,.!?\u0964\u0965]*"
_PROPER_LIST = rf"(?:{_PROPER}(?:\s+{_PROPER})?(?:\s*(?:,|&|\s+and)\s*{_PROPER}(?:\s+{_PROPER})?)*)"

# Same flags as everything else, minus IGNORECASE — see _PROPER.
_CASED = re.DOTALL

# Routing clauses, most explicit first. Each captures the recipient list in
# group "names"; the trailing forms are anchored to the end because that
# instruction is nearly always the last thing said — people finish the
# message, then say where it goes.
#
# The order is load-bearing. An explicit "send this to X" closing a transcript
# is an instruction to the app, and outranks a "tell X that ..." earlier in
# the same breath, which is part of what the speaker is saying.
_ROUTING_PATTERNS: tuple[_RoutingClause, ...] = (
    # --- shapes that speech *translation* produces -------------------------
    #
    # These come first because they are the common case now. A person
    # dictating in Telugu says the instruction wherever Telugu puts it, and
    # the translation model re-orders it into ordinary English — which is
    # almost always instruction first, message after. The clauses below the
    # divider were written for someone typing or speaking English directly,
    # and they still apply; they are simply no longer the likely input.
    # "Send this message to Abhilash, tell him the login logic needs
    # finishing today." The pronoun is what makes this unambiguous: everything
    # after "tell him" is plainly the message, not more names.
    #
    # The separator has to allow a full stop, not just a comma. Speech
    # translation splits this into two sentences as often as one — "Send this
    # message to Abhilash. Tell him to complete the login logic today." — and
    # a comma-only rule sends "Tell him to complete the login logic today"
    # as the message, which reads to the recipient as though it were about
    # somebody else.
    #
    # `lead` records which complementiser joined the two halves, because they
    # need different handling: "tell him *that* X" delivers X as a statement,
    # while "tell him *to* X" is a request and delivers as "Please X".
    _RoutingClause(
        re.compile(
            rf"(?:^|{_STOP}\s*)(?:please\s+)?(?:send|forward|share)\s+(?:this|it|that)?\s*"
            rf"(?:message\s+)?to\s+(?P<names>{_NAME_LIST})\s*[,;.]?\s*"
            rf"(?:and\s+)?(?:tell|let|inform|ask)\s+(?:him|her|them)\s+"
            rf"(?P<lead>that|to)?\s*(?P<body>.+?)\s*$",
            _FLAGS,
        ),
        body="after",
    ),
    # "Send this to Abhilash and Uday, the standup moved to ten."
    # Instruction first, message after a comma or full stop, with no verb
    # introducing it. The name list is bounded so the message cannot be read
    # as more recipients.
    _RoutingClause(
        re.compile(
            rf"(?:^|{_STOP}\s*)(?:please\s+)?(?:send|forward|share)\s+(?:this|it|that)?\s*"
            rf"(?:message\s+)?to\s+(?P<names>{_NAME_LIST})\s*[,;.]\s+"
            rf"(?P<body>.+?)\s*$",
            _FLAGS,
        ),
        body="after",
    ),
    # --- shapes for English spoken or typed directly -----------------------
    # English, message first: "... send this to Abhilash and Uday"
    _RoutingClause(
        re.compile(
            rf"(?:^|{_STOP_COMMA_OR_SPACE}\s*)(?:please\s+)?"
            rf"(?:send|forward|share)\s+(?:this|it|that)?\s*"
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
    # Below the 'that' clause on purpose: 'tell X that Y' is the more
    # specific reading, and letting these run first lets them backtrack
    # into a shorter name list to avoid the complementiser — which turns
    # 'Tell Abhilash and Uday that ...' into one recipient and a message
    # beginning 'and Uday'.
    # "Tell Abhilash the login logic needs finishing today." No
    # complementiser, so the capitalised-name list does the work the word
    # "that" would otherwise do.
    _RoutingClause(
        re.compile(
            rf"(?:^|{_STOP}\s*)(?:Please\s+)?(?:Tell|Remind|Inform|tell|remind|inform)\s+"
            rf"(?P<names>{_PROPER_LIST})\s+"
            rf"(?P<body>(?!that\b)\S.+?)\s*$",
            _CASED,
        ),
        body="after",
    ),
    # "Ask Priya to review the release notes." Rendered to the recipient as
    # "Please review the release notes" — see `_imperative` below. Delivering
    # "to review the release notes" would read as a fragment.
    _RoutingClause(
        re.compile(
            rf"(?:^|{_STOP}\s*)(?:Please\s+)?(?:Ask|ask)\s+"
            rf"(?P<names>{_PROPER_LIST})\s+to\s+(?P<body>\S.+?)\s*$",
            _CASED,
        ),
        body="imperative",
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
    # The same names in Latin script, positionally. Empty when nothing
    # supplied them — the rule-based extractor works on Latin text already,
    # so it has nothing to add.
    #
    # This exists because the recogniser now answers in the language spoken,
    # and a name in Telugu script cannot be compared to a contact row without
    # being romanised first. The resolver can romanise, via `unidecode`, and
    # does it badly enough to lose the match: `అభిలాష్` becomes `abh l ss`
    # against `abhilash`. A model that hears the name and writes "Abhilash"
    # is simply better at this, so it is asked, and `core.resolver` scores
    # the answer under the discount it already applies to transliteration.
    recipients_latin: tuple[str, ...] = ()
    # The transcript with the routing instruction removed, in the words it
    # was spoken in.
    message_body: str = ""
    # The same message in English, which is what actually gets stored and
    # sent.
    #
    # One canonical rendering rather than "whatever was said", because a
    # Telugu sentence translated into Hindi for one reader, English for
    # another and left alone for a third is three documents with no agreed
    # original — and each translation would be made from a different source.
    # With this, every other language is produced from the same text, and
    # "what did they actually say?" has one answer rather than depending on
    # who is asking. `message_body` is kept beside it and is that answer.
    #
    # Empty when nothing supplied it — the rule-based extractor works on text
    # that is already Latin and has no second rendering to offer.
    message_body_english: str = ""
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


def _imperative(body: str) -> str:
    """Turn the tail of "ask X to ..." into something addressed to X."""
    if not body:
        return body
    return f"Please {body[0].lower()}{body[1:]}"


def polish(body: str) -> str:
    """Make an extracted message read like a written sentence.

    Pulling a clause out of the middle of a sentence leaves it lower-cased and
    unpunctuated — "the login logic needs to be completed today" — which looks
    like a fragment when it lands in a chat bubble on its own. Capitalising the
    opening and closing the sentence costs nothing and is the difference
    between a message that reads as written and one that reads as scraped.

    Deliberately minimal: no rewording, no grammar correction. The meaning
    came from the translation model and this must not second-guess it.
    """
    cleaned = body.strip()
    if not cleaned:
        return cleaned

    if cleaned[0].islower():
        cleaned = cleaned[0].upper() + cleaned[1:]

    # Only for text that is actually in English. A Devanagari or Telugu
    # body closes with a danda, which the edge-trim has already removed,
    # and appending a full stop punctuates the sentence twice over in two
    # different traditions. Latin letters are the tell.
    has_latin = any("a" <= c.casefold() <= "z" for c in cleaned)
    if has_latin and cleaned[-1] not in ".!?\u0964\u0965":
        cleaned += "."

    return cleaned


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
        elif clause.body == "imperative":
            # "Ask Priya to review the notes" -> "Please review the notes."
            body = _imperative((match.group("body") or "").strip(_EDGE))
        else:
            # "Standup moved. Tell Abhilash that it starts late." keeps both
            # halves — dropping the first would lose a sentence the speaker
            # said, silently, which is worse than keeping too much.
            after = (match.group("body") or "").strip(_EDGE)
            # "tell him *to* finish it" is a request being relayed, so it is
            # delivered as one. "tell him *that* it is done" is a statement,
            # and is delivered unchanged.
            if match.groupdict().get("lead") == "to":
                after = _imperative(after)
            body = f"{before}. {after}".strip(_EDGE) if before else after

        body = polish(body)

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
        "recipients_latin": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "The same names, same order, same count, written in the Latin "
                "alphabet the way the person would spell their own name in "
                "English. Transliterate the sound; do not translate the meaning "
                "and do not correct it toward a more common name. If a name is "
                "already in Latin script, repeat it unchanged."
            ),
        },
        "message_body": {
            "type": "string",
            "description": (
                "The transcript with the routing instruction removed, and nothing "
                "else changed. Keep the speaker's own words and language."
            ),
        },
        "message_body_english": {
            "type": "string",
            "description": (
                "The same message in natural English — what the speaker would "
                "have written had they written it in English. Convey the meaning "
                "rather than the words: this is the version everyone who does not "
                "read the speaker's language will see, so it must read as a "
                "message and not as a translation. If the speaker was already "
                "speaking English, repeat it unchanged."
            ),
        },
        "language": {"type": "string", "description": "BCP-47 tag of the speech."},
    },
    "required": [
        "intent",
        "recipients",
        "recipients_latin",
        "message_body",
        "message_body_english",
        "language",
    ],
}

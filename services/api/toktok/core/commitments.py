"""Deciding which messages are worth reading.

Every message in every chat cannot go to a model. That is three problems at
once — the bill, the latency, and the fact that a typed message has never
left this server to reach a vendor before. So a message earns a model call
or it does not get one, and this module is the gate.

It is pure, it is regular expressions, and it runs in microseconds. What it
produces is not an answer — it is "this *might* contain a commitment, go and
look". The model decides; this decides what the model sees.

Two things are looked for:

**A question somebody is waiting on.** Cheap to spot: a question mark, or an
opening interrogative. Deliberately generous, because the model is the one
that has to be right and a missed question here can never be recovered.

**A promise with a deadline.** Narrower, and the narrowness is the point. A
promise needs two halves — a first-person commitment *and* a time it is due.
"I'll get to it" has no deadline, so there is nothing to remind anyone about
and it never reaches a model. That single condition is what keeps the bill
down: most chat is neither a question nor a dated promise.

The time half is a *hint*, not a parse. ``core.reminders`` has a tested
parser and it is the wrong tool here — it reads requests, "remind me
tomorrow at 11 AM to call Abhilash", and a promise is a different sentence
shape: "I'll finish it by tomorrow 11 AM" states a fact rather than asking
for anything, and that parser correctly declines it. The gate only has to
notice that a time was mentioned; working out which instant it refers to is
the model's job, and the model gets the whole sentence rather than a
regex's opinion of it.

Nothing here writes, nothing here calls out, and nothing here decides what a
message *means*.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

Kind = Literal["reply_required", "promise"]

_FLAGS = re.IGNORECASE

# Openers that make a sentence a question without a question mark. People
# drop the mark constantly in chat — "did you finish the login logic" is a
# question and "Did you finish the login logic?" is the same question.
_INTERROGATIVE = re.compile(
    r"^\s*(?:"
    r"who|what|when|where|why|how|which|whose|"
    r"is|are|was|were|am|do|does|did|"
    r"can|could|will|would|shall|should|may|might|have|has|had"
    r")\b",
    _FLAGS,
)

# "any update", "any luck", "thoughts?" — questions in everything but grammar.
_NUDGE = re.compile(r"\b(?:any\s+(?:update|luck|news|progress)|thoughts|status)\b", _FLAGS)

# First person, forward looking. The apostrophe is optional because phones
# and keyboards disagree about it, and "ill" is excluded by the word
# boundaries around the contraction forms.
_COMMITMENT = re.compile(
    r"\b(?:"
    r"i[''`]?ll|i\s+will|i\s+am\s+going\s+to|i[''`]?m\s+going\s+to|"
    r"i\s+can\s+(?:do|get|have|send|finish|share)|"
    r"let\s+me|i\s+shall|i[''`]?ll\s+try|will\s+send|will\s+share|will\s+finish"
    r")\b",
    _FLAGS,
)

# Something time-shaped. Generous on purpose: a false positive costs one
# model call on a message that turns out to be nothing, and a false negative
# loses a promise for ever.
_TIME_HINT = re.compile(
    r"\b(?:"
    r"today|tonight|tomorrow|tmrw|morning|afternoon|evening|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun|"
    r"next\s+\w+|this\s+(?:week|month|evening|afternoon|morning)|"
    r"end\s+of\s+(?:day|week|month)|eod|eow|"
    r"in\s+\d+\s*(?:min|mins|minute|minutes|hour|hours|day|days|week|weeks)|"
    r"by\s+\d{1,2}|\d{1,2}\s*(?:am|pm)|\d{1,2}:\d{2}|"
    r"\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"
    r")\b",
    _FLAGS,
)

# Said *about* a commitment rather than making one. "I'll let you know if he
# will complete it" is not somebody promising to complete it.
_HYPOTHETICAL = re.compile(r"\b(?:if|unless|whether|maybe|might|probably|hopefully)\b", _FLAGS)

# Long enough to carry a commitment. A one-word message is "ok".
MIN_LENGTH = 8


@dataclass(frozen=True, slots=True)
class Triage:
    """What a message might contain, before anything has read it properly."""

    kinds: frozenset[Kind]

    def __bool__(self) -> bool:
        return bool(self.kinds)


def triage(body: str | None) -> Triage:
    """What is worth asking a model about, if anything.

    Returns an empty result for the overwhelming majority of chat, which is
    the entire purpose.
    """
    text = (body or "").strip()
    if len(text) < MIN_LENGTH:
        return Triage(frozenset())

    kinds: set[Kind] = set()

    if "?" in text or _INTERROGATIVE.search(text) or _NUDGE.search(text):
        kinds.add("reply_required")

    if _COMMITMENT.search(text) and _TIME_HINT.search(text) and not _HYPOTHETICAL.search(text):
        # A deadline is what makes a promise trackable. Without one there is
        # no moment to remind anybody at, so it is not a promise this system
        # can do anything with — and it costs nothing to find out.
        kinds.add("promise")

    return Triage(frozenset(kinds))

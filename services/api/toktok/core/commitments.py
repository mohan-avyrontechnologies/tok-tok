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

Kind = Literal["reply_required", "promise", "assignment", "completion", "cancellation", "money"]

_FLAGS = re.IGNORECASE

# The three apostrophes a keyboard can produce, as a character class.
#
# Built rather than written inline for two reasons: a raw string cannot
# carry a \u escape, and the literal curly character trips the
# ambiguous-character lint — which is how it came to be missing from
# `_COMMITMENT` below, quietly costing every "I'll" typed on a phone.
APOS = "[" + chr(0x2019) + "'`]"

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
    rf"i{APOS}?ll|i\s+will|i\s+am\s+going\s+to|i{APOS}?m\s+going\s+to|"
    r"i\s+can\s+(?:do|get|have|send|finish|share)|"
    rf"let\s+me|i\s+shall|i{APOS}?ll\s+try|will\s+send|will\s+share|will\s+finish|"
    # The most explicit promise there is, and it was missing. "I promise to
    # finish the API docs by Thursday" matched nothing above — `i will` and
    # `i'll` were covered and the plain verb was not — so the one phrasing
    # somebody uses when they want to be held to something was the one
    # phrasing that never reached a model. Found by the safety corpus asserting
    # the opposite direction: that a genuine commitment does trip the gate.
    r"i\s+promise|promise\s+to|i\s+commit\s+to|you\s+have\s+my\s+word"
    r")\b",
    _FLAGS,
)

# Something time-shaped. Generous on purpose: a false positive costs one
# model call on a message that turns out to be nothing, and a false negative
# loses a promise for ever.
#: An amount of money, named as money.
#:
#: Its own trigger rather than something that rides on the promise pattern,
#: which is how the ledger came to miss chat entirely: "I will give you 2000
#: rupees on Friday" happened to match `_COMMITMENT` plus `_TIME_HINT`, so
#: money was only ever read out of messages that were *also* commitment-
#: shaped. "Here is the 2000 I owe you" matched nothing and was invisible.
#:
#: A bare number is deliberately not enough. "See you in 2 minutes" and "call
#: me at 5" are not debts, and a gate that fired on digits would send every
#: arrangement in the app to a model. The unit has to be named — a symbol, a
#: currency word, or one of the Indian magnitude words that only ever qualify
#: money in this context.
_MONEY = re.compile(
    r"(?:"
    # ₹2000 / Rs. 2,000 / $50 — a unit in front.
    r"[\u20b9$\u20ac\u00a3]\s*\d|(?:\brs\.?|\binr\b|\busd\b)\s*\d"
    r"|"
    # 2000 rupees / 50 dollars / 2 lakh — a unit behind.
    r"\d[\d,.]*\s*(?:rupees?|rs\.?|inr|dollars?|usd|euros?|pounds?"
    r"|lakhs?|lacs?|crores?|thousand)\b"
    r")",
    _FLAGS,
)

#: A bare number is money when a debt verb is standing next to it.
#:
#: "Here is the 2000 I owe you" names no unit and is unmistakably about
#: money. The verb is what carries it: "see you in 2 minutes" and "call me at
#: 5" have a number and no debt, so a digit alone must not be enough.
#:
#: Loose on purpose — "I paid five people 2 rupees" would pass, and the cost
#: of that is one model call on a message that mentions paying. The
#: confidence bar is what decides whether a row appears.
_DEBT_WORD = re.compile(
    r"\b(?:owe[sd]?|owing|lent|lend|borrow(?:ed|ing)?|repay|repaid|paid|pay\s+(?:back|you|me)"
    r"|settle(?:d)?\s+up|due\s+to\s+me|balance)\b",
    _FLAGS,
)

_HAS_DIGIT = re.compile(r"\d")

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

# Somebody asking somebody *else* to do something. Second person and
# imperative, which is the half this gate never had — and the reason
# "Please complete this task by tomorrow at 11 AM" produced nothing at all:
# no question mark, no opening interrogative, and not first person.
_ASSIGNMENT = re.compile(
    r"\b(?:"
    r"please\s+\w+|"
    r"can\s+you|could\s+you|would\s+you|will\s+you|"
    r"need\s+you\s+to|want\s+you\s+to|"
    r"make\s+sure\s+you|be\s+sure\s+to|"
    r"you\s+(?:need|have)\s+to|you\s+should|"
    r"assigned\s+to\s+you|over\s+to\s+you|"
    r"kindly|"
    r"let\s+me\s+know\s+(?:if|when|once)"
    r")\b",
    _FLAGS,
)

# Work reported as finished. Deliberately past tense and first person: "will
# finish" is a promise, "finished" is a completion, and the difference decides
# whether reminders start or stop.
_COMPLETION = re.compile(
    r"\b(?:"
    r"done|finished|completed|complete[d]?\s+it|"
    r"i\s+(?:have\s+)?(?:finished|completed|sent|shared|pushed|deployed|uploaded)|"
    rf"i{APOS}?ve\s+(?:finished|completed|sent|shared|pushed|deployed)|"
    rf"(?:it{APOS}?s|its)\s+(?:done|live|ready|deployed)|"
    r"sent\s+it|shipped\s+it|handed\s+over"
    r")\b",
    _FLAGS,
)

# Calling something off. Narrow on purpose — a wrong cancellation silently
# stops reminders for work that still needs doing.
_CANCELLATION = re.compile(
    r"\b(?:"
    r"never\s+mind|nevermind|cancel\s+(?:it|that|this)|"
    r"no\s+longer\s+(?:needed|required)|not\s+needed\s+any\s*more|"
    r"drop\s+(?:it|that)|ignore\s+(?:it|that|my\s+last)|"
    r"forget\s+(?:it|that)|call\s+(?:it|that)\s+off"
    r")\b",
    _FLAGS,
)

# Said *about* the past rather than about what will happen. "I sent it
# yesterday" is a statement of history, not a commitment and not a completion
# of anything currently tracked.
_PAST_REPORT = re.compile(r"\b(?:yesterday|last\s+week|last\s+month|earlier)\b", _FLAGS)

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

    # An assignment does *not* require a time. "Please review this" is work
    # somebody now owes an answer about, and the deadline may arrive in the
    # reply. That asymmetry with `promise` above is deliberate: a promise with
    # no deadline gives us nothing to do, an assignment with no deadline still
    # needs a response.
    if _ASSIGNMENT.search(text) and not _HYPOTHETICAL.search(text):
        kinds.add("assignment")

    # Completion and cancellation are only interesting when something is
    # already being tracked, and this gate does not know that — so they are
    # reported and the engine decides. Both are cheap to be wrong about in one
    # direction only: they can stop reminders, never start them.
    if _COMPLETION.search(text) and not _PAST_REPORT.search(text):
        kinds.add("completion")

    if _CANCELLATION.search(text):
        kinds.add("cancellation")

    # Money, whether or not anything was promised.
    #
    # Reported rather than decided here, like completion and cancellation
    # above: this gate says "there is an amount in here", and the extraction
    # decides whether a debt was actually agreed. Cheap to be wrong about in
    # one direction — it costs one model call on a message that mentions a
    # price — and the confidence bar on the other side is what stops a
    # mentioned price becoming a row.
    if _MONEY.search(text) or (_DEBT_WORD.search(text) and _HAS_DIGIT.search(text)):
        kinds.add("money")

    return Triage(frozenset(kinds))

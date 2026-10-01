"""What the model is asked for, and what the API gives back.

The extraction schema is the contract that decides whether this feature is
trusted. Two things in it are doing most of the work.

**`evidence_quote` is required.** The model must quote the words it relied on,
verbatim from the message. A model that cannot point at the sentence did not
find one, and the quote is what makes "why did Tok-Tok remind me about this"
answerable afterwards.

**Thresholds are per kind.** One number for all seven would be wrong by an
order of magnitude at both ends: being wrong about a completion stops a
reminder, and being wrong about an assignment tells somebody they owe work
they were never asked for.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# --- what the model may say -----------------------------------------------

ExtractedKind = Literal[
    "none",
    "assignment",
    "question",
    "acceptance",
    "promise",
    "completion",
    "cancellation",
]

#: How sure the model has to be before anything happens, per kind.
#:
#: The ordering is the argument. A false `completion` silences a reminder for
#: work that is still outstanding — annoying, recoverable, and the person who
#: said "done" is right there to correct it. A false `assignment` manufactures
#: an obligation for somebody who was never asked, and nags them about it.
#: Those should not share a threshold.
THRESHOLDS: dict[str, float] = {
    "completion": 0.60,
    "cancellation": 0.70,
    "question": 0.70,
    "acceptance": 0.75,
    "promise": 0.80,
    "assignment": 0.85,
}


def passes(kind: str, confidence: float) -> bool:
    """Whether this reading is sure enough to act on.

    An unknown kind never passes. A model inventing a category is a model
    having a bad day, and the right response is to do nothing.
    """
    threshold = THRESHOLDS.get(kind)
    return threshold is not None and confidence >= threshold


EXTRACTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "kind": {
            "type": "string",
            "enum": list(ExtractedKind.__args__),  # type: ignore[attr-defined]
            "description": (
                "What this message does. 'assignment' is asking somebody else "
                "to do something. 'promise' is committing to do something "
                "yourself. 'acceptance' is agreeing to something already "
                "asked of you. 'completion' is reporting work finished. "
                "'none' for ordinary conversation, which is most messages."
            ),
        },
        "confidence": {
            "type": "number",
            "description": "0 to 1. Be honest; a low number is a useful answer.",
        },
        "task": {
            "type": "string",
            "description": ("What is to be done, in the words used. Empty when kind is none."),
        },
        "assignee_name": {
            "type": ["string", "null"],
            "description": (
                "Who is being asked, exactly as named in the text. Null when "
                "it is not said — never guess, and never answer with a role."
            ),
        },
        "deadline_text": {
            "type": ["string", "null"],
            "description": "When it is due, in the speaker's own words. Null if unsaid.",
        },
        "deadline_at": {
            "type": ["string", "null"],
            "description": "That same moment as ISO-8601, or null if it was never said.",
        },
        "relates_to": {
            "type": ["string", "null"],
            "description": (
                "The id of the open obligation this message is about, chosen "
                "from the list provided. Null when it is about none of them — "
                "which is the correct answer for most replies."
            ),
        },
        "evidence_quote": {
            "type": "string",
            "description": (
                "The words from this message that justify the answer, copied "
                "exactly. Empty only when kind is none."
            ),
        },
    },
    "required": ["kind", "confidence", "task", "evidence_quote"],
}


def system_prompt(*, now: dt.datetime, timezone: str, open_items: str) -> str:
    """What the model is told before it reads one message.

    `open_items` is the structural addition over the old engine: without the
    obligations already open for this person, "Yes, I'll do it by 11" is an
    unattached promise, and there is no way to know it accepted the task
    somebody set an hour ago.
    """
    return (
        "You read one chat message and report what it does.\n\n"
        f"The time is {now.isoformat()} and the reader's timezone is {timezone}. "
        "Resolve any deadline against those.\n\n"
        "Most messages do nothing. 'none' is the common and correct answer, "
        "and reporting 'none' confidently is more useful than finding a task "
        "in a greeting.\n\n"
        "Never treat these as commitments: hypotheticals ('if we need to'), "
        "work reported as already done in the past ('I sent it yesterday'), "
        "quoted or forwarded text, or somebody thinking aloud.\n\n"
        "A reply that does not address an open item is 'none', even when it "
        "is polite and prompt. 'Sorry, I'm in a meeting' accepts nothing.\n\n"
        f"Open items this person is involved in:\n{open_items or '(none)'}\n\n"
        "Set relates_to only when the message is clearly about one of them."
    )


# --- what the API returns -------------------------------------------------


class ObligationEventOut(BaseModel):
    event: str
    from_state: str | None
    to_state: str
    actor: str
    evidence: str | None
    created_at: dt.datetime


class ObligationOut(BaseModel):
    id: str
    kind: str
    state: str
    task: str
    owner_id: str
    assigner_id: str | None
    source_kind: str
    source_id: str
    conversation_id: str | None
    deadline_at: dt.datetime | None
    deadline_text: str | None
    accepted_at: dt.datetime | None
    completed_at: dt.datetime | None
    next_reminder_at: dt.datetime | None
    reminder_count: int
    evidence: str | None
    confidence: float
    created_at: dt.datetime
    # Only on the detail view: a list of fifty obligations does not want fifty
    # event logs attached to it.
    events: list[ObligationEventOut] = []


class ObligationListResponse(BaseModel):
    obligations: list[ObligationOut]


class SnoozeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    minutes: Annotated[int, Field(ge=1, le=60 * 24 * 7)]


class ReassignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    owner_id: Annotated[str, Field(min_length=1, max_length=40)]

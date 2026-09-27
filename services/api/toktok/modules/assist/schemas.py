"""What the model is asked to find in a message, and what it may answer.

One schema, three outcomes, because a message is read once and the reading
has to be able to say "nothing here". A schema that could only describe a
commitment would force the model to invent one.
"""

from __future__ import annotations

from typing import Any

# How sure the model has to be before anything is written. Below this the
# reading is recorded — so it is never repeated — and acted on by nobody.
#
# Set high, deliberately. A reminder that should not exist is worse than a
# reminder that does not: the first teaches somebody to distrust every
# reminder after it, and the second is simply the product they had before
# this feature. The number is stored on every row so it can be retuned
# against real traffic rather than guessed at twice.
MIN_CONFIDENCE = 0.7

COMMITMENT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "kind": {
            "type": "string",
            "enum": ["none", "reply_required", "promise"],
            "description": (
                "'reply_required' when the speaker asked something and is waiting "
                "on an answer. 'promise' when the speaker committed to doing "
                "something by a stated time. 'none' for anything else, which is "
                "most messages."
            ),
        },
        "confidence": {
            "type": "number",
            "description": (
                "How certain you are, 0 to 1. Be honest rather than generous: "
                "below 0.7 nothing is created, which is the correct outcome for "
                "an ambiguous message."
            ),
        },
        "summary": {
            "type": "string",
            "description": (
                "What it is about, as a short noun phrase in English — 'the login "
                "logic', 'the deployment', 'sending the application'. Not a "
                "sentence, and never the speaker's whole message. This is read "
                "back to somebody inside a reminder, so it has to make sense on "
                "its own, hours later, with no chat around it."
            ),
        },
        "due_at": {
            "type": ["string", "null"],
            "description": (
                "For a promise: when it was committed for, ISO 8601 with an "
                "offset. Null for anything else, and null when the speaker gave "
                "no time — never invent one. A promise with no deadline cannot "
                "be followed up and is not a promise here."
            ),
        },
    },
    "required": ["kind", "confidence", "summary", "due_at"],
}


def system_prompt(*, now: str, timezone: str) -> str:
    """The instruction, with a clock in it.

    The clock is not optional. Without it "tomorrow 11 AM" means nothing to
    a model — run against production it answered with a date in 2023,
    confidently and with no offset. A deadline is the whole of a promise, so
    the model is told what "now" is and which zone the speaker is in,
    exactly as the reminder parser is.
    """
    return (
        _SYSTEM + f"\n\nThe speaker's timezone is {timezone} and the current time is "
        f"{now}. Resolve 'tomorrow', 'Friday' and 'this evening' against "
        "those, and always include the offset in due_at."
    )


_SYSTEM = (
    "You read one message from a chat and decide whether it creates a "
    "commitment.\n\n"
    "A 'reply_required' is a question the speaker is waiting on an answer "
    "to. Rhetorical questions, jokes and questions the speaker answers "
    "themselves are not.\n\n"
    "A 'promise' is the speaker committing to do something by a time they "
    "stated. 'I'll try', 'maybe tomorrow' and anything conditional are not "
    "promises — a person reminded of a thing they hedged about will turn "
    "this feature off.\n\n"
    "Most messages are 'none'. Say so freely."
)

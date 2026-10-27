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

from pydantic import BaseModel, ConfigDict, Field, field_validator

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


#: How plainly a sentence has to state money before a ledger row is written.
#:
#: This is a *recognition* bar and not a confirmation gate, and the
#: difference is the whole reason it survived when the gate did not. Nothing
#: is proposed any more — a debt that is heard is recorded — but the schema
#: explicitly tells the model to score low for "anything joking,
#: hypothetical, a price being discussed, or a number that might not be money
#: at all", and a number that might not be money is not a commitment anybody
#: heard.
#:
#: Lower than the 0.95 it replaces, which was asking a different question:
#: that number was the bar for acting *without asking*, and there is no
#: longer an asking to contrast it with. This one asks only whether the
#: sentence was about money, which is the same question `passes` asks about
#: tasks and sits in the same range.
MONEY_HEARD = 0.70


def heard_as_money(confidence: float) -> bool:
    """Whether this reading is about money at all.

    Unparseable is no, like everywhere else here: a model returning
    something that is not a number is a model having a bad day, and the
    right response is to do nothing.
    """
    try:
        return float(confidence) >= MONEY_HEARD
    except (TypeError, ValueError):
        return False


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
        "money": {
            "type": ["object", "null"],
            "description": (
                "A debt this message states, or null. Independent of `kind` "
                "— a message can settle a debt and commit to nothing, or "
                "promise work and mention no money. Null is the normal "
                "answer."
            ),
            "properties": {
                "direction": {
                    "type": "string",
                    "enum": ["owed_to_me", "owed_by_me"],
                    "description": (
                        "From the point of view of the PERSON WHO SENT this "
                        "message. 'owed_by_me' when the sender owes it — "
                        "'I will give you 2000'. 'owed_to_me' when the "
                        "sender is owed it — 'you still owe me 2000'. Say "
                        "nothing rather than guess: a debt recorded "
                        "backwards asks somebody for money they are owed."
                    ),
                },
                "amount": {
                    "type": "string",
                    "description": "Digits only: '2000', '1500.50'. No symbols, no commas.",
                },
                "currency": {
                    "type": "string",
                    "description": "ISO code: 'INR' for rupees, 'USD' for dollars.",
                },
                "note": {
                    "type": ["string", "null"],
                    "description": "What it was for, in a few words, if said.",
                },
                "settles": {
                    "type": "boolean",
                    "description": (
                        "True when this message reports money that has "
                        "ALREADY changed hands — 'here is the 2000', 'paid "
                        "you back'. False for a future promise. A settlement "
                        "is not a new debt."
                    ),
                },
                "confidence": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1,
                    "description": (
                        "How plainly this message states the debt, 0 to 1. "
                        "A debt is recorded without asking, so use 0.95 or "
                        "above only when the amount and the direction are "
                        "both unambiguous. Lower for anything joking, "
                        "hypothetical, a price being discussed, or a number "
                        "that might not be money at all."
                    ),
                },
            },
            "required": ["direction", "amount", "confidence"],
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
        "Report `money` whenever the message states a debt, independently of "
        "`kind`. A message can settle a debt and commit to nothing; a message "
        "can promise work and mention no money. A price being discussed, a "
        "cost mentioned in passing and a joke are not debts.\n\n"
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


#: A state, as a word a person can read.
#:
#: Server-side rather than in each client, because there are two clients and
#: eleven states, and a vocabulary that disagrees between web and Android is a
#: support conversation about whether "Unacknowledged" and "No answer" are the
#: same thing. English by decision 7.
STATE_LABELS: dict[str, str] = {
    # Not "Suggested", and no longer "Needs confirming" either. The word has
    # to say what is being asked of the person looking at it, and the state
    # now means one thing: a task heard about them in somebody else's
    # recording, which they have not agreed to.
    #
    # "Needs confirming" reads as paperwork on a task that is already yours.
    # This reads as the truth from either side of the row — the person it
    # landed on has not accepted it, and the person whose words created it is
    # waiting to find out whether they will.
    "suggested": "Not accepted yet",
    "waiting_for_response": "Waiting for reply",
    "accepted": "Accepted",
    "promised": "Promised",
    "due_soon": "Due soon",
    "completed": "Done",
    "overdue": "Overdue",
    "abandoned": "Given up on",
    "declined": "Declined",
    "unacknowledged": "No answer",
    "cancelled": "Cancelled",
    "reassigned": "Passed on",
    # Present tense, because this is the one state that is actively doing
    # something to the person while they read it.
    "nagging": "Reminding you",
    # Deliberately not "Dismissed", which sounds like a verdict on the task.
    # It is a verdict on the suggestion: the agent was wrong to raise it.
    "dismissed": "Not a task",
}


def label_for(state: str) -> str:
    """The word for a state, or the raw value if it is somehow unknown.

    Falls back rather than raising: a state the client cannot name is a bad
    row to show, and a blank screen is worse.
    """
    return STATE_LABELS.get(state, state.replace("_", " ").capitalize())


class ObligationOut(BaseModel):
    id: str
    kind: str
    state: str
    #: `state` is for filtering, this is for showing. See `STATE_LABELS`.
    state_label: str = ""
    task: str
    owner_id: str
    assigner_id: str | None
    # Names rather than only ids, because every row in every view shows the
    # other person and a client resolving ids would make one request per row.
    owner_name: str | None = None
    assigner_name: str | None = None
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
    # How much it may insist, and where and when it starts.
    importance: str = "normal"
    trigger: str = "none"
    place_id: str | None = None
    #: Where it applies in the words that were used, even when no saved place
    #: matches. What makes a suggestion recognisable before anybody has
    #: chosen a place for it.
    place_text: str | None = None
    #: Null unless somebody snoozed it. Shown so a quiet task does not read
    #: as a broken one.
    snoozed_until: dt.datetime | None = None
    #: Null unless somebody held it, for the same reason as the line above
    #: and more strongly: a snooze expires by itself and a hold does not, so
    #: a paused task is quiet indefinitely and has to say so.
    paused_at: dt.datetime | None = None
    created_at: dt.datetime
    # Only on the detail view: a list of fifty obligations does not want fifty
    # event logs attached to it.
    events: list[ObligationEventOut] = []
    #: Whether this appeared because a model was confident, rather than
    #: because somebody made it. Shown on the row — a task nobody remembers
    #: creating needs to say where it came from, and that is most of what
    #: makes acting without asking acceptable.
    auto: bool = False
    #: Whether one tap still reverses it. Computed by the server from the
    #: state, the reminder count and how it was created, so that two clients
    #: cannot disagree about whether to show the button. See
    #: `core/autonomy.py::can_undo`.
    undoable: bool = False


class PersonItCouldBe(BaseModel):
    """One of the people a shared name might have meant."""

    user_id: str
    #: The first name, which for two namesakes is identical by definition.
    display_name: str
    #: What the picker shows. The full name when there is one, so the two
    #: options read "Hari Prasad" and "Hari Kumar" rather than "Hari" twice —
    #: a question that answers itself with neither.
    full_name: str
    #: What the owner calls them, when they have said. Shown beside the full
    #: name because it is often the thing that makes the answer obvious:
    #: "Hari Prasad (Hari anna)".
    known_as: str | None = None
    #: How well the name matched, 0 to 1. Shown, not hidden — somebody
    #: deciding between two people deserves to know the product had no idea.
    confidence: float


class WhoItCouldBeResponse(BaseModel):
    """ "Which Hari?", with everything needed to answer it."""

    #: The words that were said, which is what the question is about.
    said: str
    #: Why the product is asking, in a sentence. Shown on the card.
    reason: str
    #: Best first. Empty means nobody plausible was found at all, which is a
    #: different question — "who is Hari?" — and the client says so rather
    #: than rendering an empty list under a prompt to choose.
    people: list[PersonItCouldBe] = []


class HandOverRequest(BaseModel):
    """ "That Hari."

    `remember` is what stops the product asking twice. Defaulted true because
    that is nearly always what somebody means by answering — and false is
    there for the genuine one-off: two Haris, and this particular task is for
    the one you almost never mean.
    """

    model_config = ConfigDict(extra="forbid")

    user_id: str
    remember: bool = True


class TypedTaskRequest(BaseModel):
    """A task somebody wrote down themselves.

    No `deadline_at` and no trigger. Those exist on the row and are set from
    it afterwards — a typed task with a time is a *reminder* and goes through
    `/v1/reminders`, which is built around having a moment. This is the other
    shape: "call the bank", with no when and no where.

    It is not silent. An open task starts asking after the delay on the
    account and then keeps asking until it is done — see
    `obligations.OPEN_TASK_CHOICES`.
    """

    model_config = ConfigDict(extra="forbid")

    task: Annotated[str, Field(min_length=1, max_length=2000)]
    #: Not a `Literal`, for the same reason as on the update request: a
    #: client one version ahead sending a word this server has not heard of
    #: should get a normal task rather than a 422 in the middle of writing
    #: one down. Coerced by `importance_of`.
    importance: str | None = None

    @field_validator("task")
    @classmethod
    def refuse_a_blank_task(cls, value: str) -> str:
        """Stripped, and refused when nothing is left.

        `min_length=1` passes three spaces, which produced a task with an
        empty title and a reminder scheduled on it — a row that will chase
        somebody about nothing, every fifteen minutes, with no words on it to
        say what it was. Found by its own test rather than in use, which is
        the only reason it is not in production.
        """
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Say what the task is.")
        return cleaned


class ObligationListResponse(BaseModel):
    obligations: list[ObligationOut]


# --- the four views -------------------------------------------------------


class ViewItem(BaseModel):
    """One row in one of the five views.

    Obligations and self-set reminders both become this. A person does not
    care which table a thing came from — "call the bank at 4" and "B owes me
    the deck" belong in the same list, sorted by when they matter — and
    making the clients merge two differently-shaped collections is how you
    get two clients that merge them differently.

    `source` survives for the things that genuinely differ: only an
    obligation has an event log. Pausing used to be on that list and is not
    any more — item 7, stage 3 — which is one fewer reason for the two
    halves to exist.
    """

    id: str
    source: Literal["obligation", "reminder"]
    title: str
    state: str
    state_label: str
    #: Held by the person until they say otherwise, and therefore silent.
    #:
    #: Its own field rather than read off `state_label`, which is prose: a
    #: client deciding whether to offer "Resume" should not have to match on
    #: a word that could be translated or reworded.
    paused: bool = False
    deadline_at: dt.datetime | None
    #: Who the other party is, from the reader's point of view. Null for a
    #: reminder somebody set for themselves — there is no other party.
    other_party_id: str | None = None
    other_party_name: str | None = None
    #: What the reader is, in this row: on the hook, or waiting. `self` is a
    #: reminder of your own, which is neither.
    role: Literal["mine", "theirs", "self"]
    kind: str | None = None
    #: Where it came from, for the tap-through to the message or recording.
    source_kind: str | None = None
    source_ref: str | None = None
    conversation_id: str | None = None
    #: How insistent it is, and where and when it starts chasing. On the row
    #: rather than only on the detail view because a suggestion is decided
    #: from the list — "bring tiffin, at home" is the whole of what somebody
    #: needs to say yes to, and making them open it first would make
    #: confirming four items from a meeting four round trips.
    importance: str = "normal"
    trigger: str = "none"
    #: The saved place a trigger watches. On the row because the confirm card
    #: has to show which place is chosen and offer a different one.
    place_id: str | None = None
    #: In the words that were used, which is what makes it recognisable
    #: before any saved place has been matched to it.
    place_text: str | None = None
    #: What the chosen place is called, once one is chosen.
    #:
    #: Sent rather than left to the client to look up, and that is a fix
    #: rather than a convenience. A client resolved this against its own list
    #: of places — and that list deliberately excludes the `mentioned` ones,
    #: so a task tied to Manikonda rendered as "When I arrive" with no place
    #: at all. The server knows about every kind of place; the screen should
    #: not have to.
    place_label: str | None = None
    #: Who it is *for*, in the words that were used, when the product could
    #: not settle which person that is.
    #:
    #: Set means the row reads "for Hari — which one? tap to pick" and is
    #: waiting on the reader to say. Null on every ordinary row, which is
    #: nearly all of them.
    #:
    #: There was an `asked_by_text` here that looked like the mirror of
    #: this and was dead — no column behind it, never set, always null. It
    #: has been removed. The cases were not mirrors anyway: knowing that
    #: "Amma" asked needs no decision, because the task is yours either way,
    #: while not knowing which Hari means not knowing whose task it is.
    for_text: str | None = None
    #: Whether this appeared because a model was confident, rather than
    #: because somebody made it. Shown on the row — a task nobody remembers
    #: creating needs to say where it came from, and that is most of what
    #: makes acting without asking acceptable.
    auto: bool = False
    #: Whether one tap still reverses it. Computed by the server from the
    #: state, the reminder count and how it was created, so that two clients
    #: cannot disagree about whether to show the button. See
    #: `core/autonomy.py::can_undo`.
    undoable: bool = False


class ObligationViewsResponse(BaseModel):
    """Five lists, not seven, and the fifth is new rather than restored.

    Server-computed because `today` is a fact about the reader's timezone, and
    two clients deciding it independently is two chances to disagree about
    which day an 11:30 PM deadline belongs to. The reminders API already
    splits its buckets here for exactly that reason.

    `suggested` is always empty now and is kept for the shape. Nothing is
    proposed any more: a task about you is created live, and a task about
    somebody else is created on their list in `suggested` *state* — which
    reaches them in `mine`, as a row reading "From Sharath's recording: …"
    with Accept and "Not mine" on it, and reaches the person whose recording
    it was in `theirs`. Filing those in a side list is what the old bucket
    did, and it is how a question that needs an answer goes a week without
    one.
    """

    #: Always empty. Kept so a client one version behind still parses this
    #: response; the rows it used to carry are in `mine` and `theirs` now,
    #: still in `suggested` state, and still chasing nobody.
    suggested: list[ViewItem] = []
    today: list[ViewItem]
    mine: list[ViewItem]
    theirs: list[ViewItem]
    done: list[ViewItem]


class UpdateObligationRequest(BaseModel):
    """Correcting what the model read.

    Every field optional: a PATCH that fixes the deadline must not blank the
    task. Setting `deadline_at` to null is how a wrongly-invented deadline is
    removed, which is why the unset case and the null case are told apart by
    `exclude_unset` at the call site rather than by treating null as absent.
    """

    model_config = ConfigDict(extra="forbid")

    task: Annotated[str, Field(min_length=1, max_length=2000)] | None = None
    deadline_at: dt.datetime | None = None
    deadline_text: Annotated[str, Field(max_length=500)] | None = None
    # Not typed as a Literal, deliberately. An out-of-range value is coerced
    # to the quiet default by `importance_of` rather than rejected: a client
    # one version ahead sending a word this server has not heard of should get
    # a normal task, not a 422 in the middle of confirming one.
    importance: str | None = None
    trigger: str | None = None
    place_id: str | None = None
    place_text: Annotated[str, Field(max_length=200)] | None = None


class ConfirmTaskRequest(BaseModel):
    """Agreeing to a suggestion, with the corrections in the same breath.

    Every field optional and the whole body optional at the call site, because
    the common confirmation is a tap with nothing attached. The fields are
    here for the other common one — "yes, and remind me when I get home" —
    which is one decision and should not be two requests.
    """

    model_config = ConfigDict(extra="forbid")

    task: Annotated[str, Field(min_length=1, max_length=2000)] | None = None
    deadline_at: dt.datetime | None = None
    deadline_text: Annotated[str, Field(max_length=500)] | None = None
    importance: str | None = None
    trigger: str | None = None
    place_id: str | None = None
    place_text: Annotated[str, Field(max_length=200)] | None = None


class FenceOut(BaseModel):
    """A circle this phone should watch, because a task is waiting at it.

    Sent to the phone so it can hand the boundary to Android's own geofencing,
    which does the watching in the OS rather than in this app. Only places
    with a live place-triggered task appear: a saved place nobody has tied a
    reminder to is a label, not a fence, and registering it would cost battery
    for nothing.
    """

    place_id: str
    label: str
    latitude: float
    longitude: float
    radius_m: int
    #: Which edges matter here. A place can have an arriving task and a
    #: leaving task at once, and the phone needs both registered — but a
    #: place with only one wants only one reported.
    arrive: bool = False
    leave: bool = False


class FenceListResponse(BaseModel):
    """What to watch. An empty list is the normal answer and means stop."""

    fences: list[FenceOut] = []


class ClearedResponse(BaseModel):
    """How many rows a clear-all removed.

    A count rather than nothing, so the screen can say "12 cleared" instead
    of leaving somebody to infer it from a list that emptied. Zero is a real
    answer and worth saying too — it means the view was already empty, which
    is different from the button not working.
    """

    cleared: int


class CrossingRequest(BaseModel):
    """A place boundary the phone has already decided was crossed.

    Deliberately not a position. The phone holds the hysteresis, the accuracy
    gating and the dwell, in Android's own geofencing — and sends the
    conclusion rather than the position, so
    coordinates never leave the device for this feature. A server deciding
    arrivals for itself would need a stream of positions to decide from, which
    is the thing location history is opt-in for.
    """

    model_config = ConfigDict(extra="forbid")

    place_id: str
    crossing: Literal["arrive", "leave"]
    #: Whether this is the platform saying where the phone already is, rather
    #: than reporting a journey.
    #:
    #: Android volunteers an enter for every fence the phone is standing in
    #: the moment one is registered, and registering happens whenever the
    #: fence set changes — including when somebody sets a new place reminder
    #: while sitting at home. The phone can tell the two apart because it
    #: knows when it registered; the server cannot, and this is how it is
    #: told. Defaulted false so an older client still reports crossings the
    #: way it always has.
    initial: bool = False


class CrossingResponse(BaseModel):
    """What started chasing, so the phone knows whether to say anything.

    An empty list is the common answer and is not a failure: most crossings
    concern no task at all, and a phone that reported one should hear so
    rather than waiting on a timeout.
    """

    started: list[ViewItem] = []


class SnoozeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    minutes: Annotated[int, Field(ge=1, le=60 * 24 * 7)]


class ReassignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    owner_id: Annotated[str, Field(min_length=1, max_length=40)]

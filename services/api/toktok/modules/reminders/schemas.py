"""Reminder shapes.

Everything a client sees about a reminder is English by construction, for the
same reason ``TranscriptOut`` is: the regional-language words are not a field
here — not hidden, not optional, simply absent. A client cannot display what
it was never sent.

``due_label`` and ``recurrence_label`` are rendered server-side rather than
left to each client. Two clients formatting "Tomorrow · 10:00 AM" from a UTC
instant and a zone is two chances to disagree about what day it is, and the
confirmation card is the one screen where that must not happen.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

ReminderStatus = Literal["pending", "completed", "cancelled", "paused"]

# What kind of thing a reminder is. Distinct from `status`, which is where it
# is in its life, and from `source`, which is how it was created.
#
# Nothing branches on this yet — every type fires identically, and `freq` is
# still the only thing the scheduler reads. It exists now so the rows written
# from today onward carry it, rather than a later migration having to guess
# retrospectively what each one was.
#
# Lowercase to match `status`, `source` and `freq`; the constraint on the
# column lists the same eight.
ReminderType = Literal[
    "personal",
    "reply_required",
    "follow_up",
    "promise",
    "deadline",
    "meeting",
    "task",
    "recurring",
]
Frequency = Literal["daily", "weekly", "monthly"]

Title = Annotated[str, Field(min_length=1, max_length=200)]


class RecurrenceOut(BaseModel):
    """A repeat rule, as the client receives it."""

    freq: Frequency
    interval: int
    # 0 is Monday, matching datetime.weekday().
    by_weekday: list[int]
    by_monthday: int | None
    hour: int
    minute: int
    # "Every Monday at 9:00 AM". English, rendered once, server-side.
    label: str


class RecurrenceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    freq: Frequency
    interval: Annotated[int, Field(ge=1, le=52)] = 1
    by_weekday: Annotated[list[Annotated[int, Field(ge=0, le=6)]], Field(max_length=7)] = []
    by_monthday: Annotated[int, Field(ge=1, le=31)] | None = None
    hour: Annotated[int, Field(ge=0, le=23)] = 9
    minute: Annotated[int, Field(ge=0, le=59)] = 0


class ReminderOut(BaseModel):
    """One reminder."""

    id: str
    # English, always.
    title: str
    due_at: dt.datetime
    # The zone the rule is expressed in, so a client can show the time in the
    # zone it was *set* in rather than the one the reader happens to be in.
    timezone: str
    status: ReminderStatus
    type: ReminderType
    recurrence: RecurrenceOut | None
    # "Tomorrow · 10:00 AM" — what the confirmation card and the list show.
    due_label: str
    snoozed: bool
    last_fired_at: dt.datetime | None
    fire_count: int
    completed_at: dt.datetime | None
    source: Literal["text", "voice"]
    # The language that was *spoken*, as a tag. A label, never a sample of
    # the speech, and null for anything typed.
    language: str | None
    created_at: dt.datetime


class ReminderListResponse(BaseModel):
    reminders: list[ReminderOut]
    # Split out rather than left for the client to compute: "today" depends on
    # the user's zone, and the server is the only place that knows it for
    # certain.
    #
    # `overdue` is its own list because a one-off stays pending after it fires
    # — so it can still be snoozed or completed — and without a lower bound on
    # "today" those accumulate there for ever.
    overdue: list[ReminderOut] = []
    today: list[ReminderOut]
    upcoming: list[ReminderOut]


# ---------------------------------------------------------------------------
# Understanding
# ---------------------------------------------------------------------------
ReminderAction = Literal[
    "create",
    #: A task with no time and no place. The client posts this to
    #: `/v1/obligations` rather than here — see `core.reminders.Action`.
    "create_task",
    "list_today",
    "list_upcoming",
    "cancel",
    "reschedule",
    "snooze",
    "complete",
    "pause",
    "resume",
    "unknown",
]


class ParseReminderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The English transcript, typed or spoken. When spoken it comes from
    # /v1/ai/transcribe unchanged — there is no second speech path.
    text: Annotated[str, Field(min_length=1, max_length=2000)]
    # The speaker's IANA zone. The client knows this and the server does not
    # get to guess it; when absent, the account's stored zone is used.
    timezone: Annotated[str, Field(max_length=64)] | None = None
    # What was spoken, for the audit trail. The text is already English.
    language: Annotated[str, Field(max_length=16)] | None = None
    source: Literal["text", "voice"] = "text"


class ReminderPreview(BaseModel):
    """What we understood — and nothing written down yet.

    This endpoint never creates anything. The whole feature rests on the user
    seeing the English title and the resolved time and agreeing to it before a
    row exists, which is the same shape voice routing uses for recipients.
    """

    action: ReminderAction
    title: str
    due_at: dt.datetime | None
    due_label: str
    recurrence: RecurrenceOut | None
    timezone: str

    # True when we could not safely act. The client shows `question` and asks
    # again rather than creating something at a guessed time.
    needs_clarification: bool
    question: str

    # For the actions that target existing reminders: what matched. Empty when
    # nothing did; more than one entry means the request was ambiguous and
    # the user must choose, which is why this is a list and not an id.
    matches: list[ReminderOut] = []
    # True when `matches` holds more than one and we refused to act.
    ambiguous: bool = False

    #: Where to be reminded, in the words that were said: "Aminpur".
    #:
    #: Empty when no place was named. A place is an answer to "when", so a
    #: preview carrying one is not `needs_clarification` for want of a time.
    #: The client resolves it — one question, answered once, remembered — and
    #: sends back a `place_id`. Until that happens nothing is stored: the
    #: words are not a coordinate and a fence needs one.
    place_text: str = ""
    #: A destination the speaker mentioned travelling to: "home".
    #:
    #: Context, and deliberately not a trigger. No trigger in this product
    #: can express "while heading somewhere" — a geofence answers "are they
    #: near this circle" and has no notion of a route — so this is shown
    #: beside the task and not acted on. Carried rather than dropped because
    #: silently narrowing "near Aminpur on the way home" to "near Aminpur,
    #: ever" is a change to what somebody asked for that they cannot see.
    heading_to: str = ""
    #: Whether this person has somewhere saved for `heading_to`.
    #:
    #: False when they named home or the office and have not saved one. The
    #: words are all the server has, and "home" is not a geocoding question —
    #: sent to a geocoder it comes back with a town in Michigan. So the
    #: client asks rather than guessing, which is the rule for every
    #: ambiguous place here.
    destination_known: bool = True

    # For snooze.
    snooze_minutes: int | None = None
    # Why the parse landed here, for the audit record and for debugging a
    # misread without re-running it.
    reason: str = ""


class CreateReminderRequest(BaseModel):
    """Confirming a preview, or creating one outright.

    Deliberately takes the resolved fields rather than a preview id: the user
    may have edited the title or the time on the confirmation card, and a
    server that re-read a stored preview would quietly discard those edits.
    """

    model_config = ConfigDict(extra="forbid")

    title: Title
    #: When it fires. Required even for a place reminder, and the reason is
    #: the old table's NOT NULL: a client that has been sending this since
    #: the first build keeps working. A place reminder is given a far-future
    #: instant it will never reach, which is what the reminders table did for
    #: its own place reminders before item 6 — see `NO_DEADLINE`.
    due_at: dt.datetime
    #: Which saved place this fires at, when it fires at a place.
    #:
    #: An id and never a name. The words somebody said are not a coordinate,
    #: and turning them into one is a question with more than one answer —
    #: asked once by the client through `/v1/places/resolve`, answered by the
    #: person, remembered for ever. Accepting a name here would be this
    #: surface guessing, which is the whole failure being fixed.
    place_id: Annotated[str, Field(max_length=32)] | None = None
    #: `arrive` or `leave` for a place reminder; absent for a timed one.
    #:
    #: Both halves are required together. A trigger with no place can never
    #: fire and a place with no trigger is never watched, and either alone is
    #: a reminder somebody was told was set.
    trigger: Literal["arrive", "leave"] | None = None
    #: What was said about a journey: "home". Shown, never acted on — no
    #: trigger here can express "while heading somewhere". Stored so the task
    #: still says what was asked for.
    heading_to: Annotated[str, Field(max_length=120)] | None = None
    timezone: Annotated[str, Field(max_length=64)] | None = None
    # Defaulted rather than required: everything creating reminders today is
    # a person asking to be reminded of something, and making every caller
    # name that would be ceremony. The engine that sets the other seven will
    # pass them explicitly.
    type: ReminderType = "personal"
    recurrence: RecurrenceIn | None = None
    source: Literal["text", "voice"] = "text"
    source_transcript: Annotated[str, Field(max_length=2000)] | None = None
    language: Annotated[str, Field(max_length=16)] | None = None


class UpdateReminderRequest(BaseModel):
    """Every field optional: editing the time must not blank the title."""

    model_config = ConfigDict(extra="forbid")

    title: Title | None = None
    due_at: dt.datetime | None = None
    timezone: Annotated[str, Field(max_length=64)] | None = None
    # Explicitly nullable: sending null removes the repeat and leaves a
    # one-off, which is a thing users ask for and a PATCH that could only add
    # a rule could not express.
    recurrence: RecurrenceIn | None = None
    clear_recurrence: bool = False


class SnoozeReminderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Bounded: a "snooze" measured in weeks is a reschedule, and letting it
    # through here would hide that in the wrong audit action.
    minutes: Annotated[int, Field(ge=1, le=60 * 24 * 7)] = 10

"""Turning "remind me tomorrow at 10 AM to call Abhilash" into a time and a title.

The sibling of ``core.intent``, and deliberately built the same way: pure
functions over text, no database, no network, no model. Real extraction is
Claude's job when a model is configured — ``REMINDER_SCHEMA`` at the bottom is
the shape it must fill — and what lives here is the **rule-based fallback**
that runs when one is not.

Three things this module refuses to do, because each one produces a reminder
that fires at the wrong time, which is worse than no reminder at all:

- **Guess a time that was not said.** "Remind me to call Abhilash" has no
  when in it. That returns ``needs_clarification``, not a default of 9 AM.
- **Do arithmetic in UTC.** Every calculation happens in the user's own zone
  and is converted at the end. "Every Monday at 9 AM" is 9 AM in *their*
  morning on both sides of a daylight-saving change, which a naive
  ``+ timedelta(days=7)`` gets wrong twice a year.
- **Resolve which existing reminder was meant.** "Cancel my electricity bill
  reminder" yields a *query*; matching it against rows — and refusing when
  more than one matches — is the service's job, where the rows are.

The input is always English. By the time a transcript reaches here it has been
through speech *translation* (see ``providers/sarvam``), so the Telugu and
Hindi clause shapes ``core.intent`` carries are not needed here: what arrives
is the English rendering of what was said.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from toktok.core import places_said

# What the speaker wants done. "create" is the common case; the rest operate on
# reminders that already exist, and all of them hand a query to the service
# rather than deciding for themselves which row was meant.
Action = Literal[
    "create",
    # A task with no time and no place: "call the bank".
    #
    # Its own action rather than a `create` with a null `due_at`, because the
    # two go to different places. A `create` becomes a reminder, which is a
    # row built around a moment — `ReminderOut.due_at` is not nullable and
    # `due_label` is derived from it — and bending that shape to carry a
    # timeless row would change the facade every existing client reads.
    #
    # A task is an obligation, which is where open tasks already live and
    # already get the delay-then-chase behaviour. So the parse says which
    # kind of thing was asked for, and the client posts it to the right
    # endpoint.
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

Frequency = Literal["daily", "weekly", "monthly"]

_FLAGS = re.IGNORECASE | re.DOTALL

# Trailing punctuation and whitespace, for str.strip().
_EDGE = " \t.,;:!?\n"

DEFAULT_TIMEZONE = "Asia/Kolkata"

# When a recurrence names days but no clock time — "every Monday" — this is
# the hour it lands on. It is a *stated* default rather than a guess at an
# unstated one: the confirmation card shows "9:00 AM" and the user either
# accepts it or says otherwise. A one-off with no time at all is a different
# matter and is refused outright.
DEFAULT_RECURRING_HOUR = 9

# A reminder further out than this is more likely a parse that swallowed a
# number than a real intention.
MAX_HORIZON_DAYS = 366 * 2

MAX_TITLE_LENGTH = 200

_WEEKDAYS: dict[str, int] = {
    "monday": 0,
    "mon": 0,
    "tuesday": 1,
    "tues": 1,
    "tue": 1,
    "wednesday": 2,
    "wed": 2,
    "thursday": 3,
    "thurs": 3,
    "thu": 3,
    "friday": 4,
    "fri": 4,
    "saturday": 5,
    "sat": 5,
    "sunday": 6,
    "sun": 6,
}

_MONTHS: dict[str, int] = {
    "january": 1,
    "jan": 1,
    "february": 2,
    "feb": 2,
    "march": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "june": 6,
    "jun": 6,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sept": 9,
    "sep": 9,
    "october": 10,
    "oct": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
}

# Named parts of the day. Each maps to a real hour, so "tomorrow evening"
# resolves to something the confirmation card can show rather than staying
# vague on screen and surprising the user at fire time.
_DAYPARTS: dict[str, tuple[int, int]] = {
    "morning": (9, 0),
    "noon": (12, 0),
    "midday": (12, 0),
    "afternoon": (15, 0),
    "evening": (18, 0),
    "tonight": (20, 0),
    "night": (20, 0),
    "midnight": (0, 0),
}

_WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

# Longest first, so "tues" is tried before "tue" and the alternation does not
# match a prefix and leave a stray letter behind.
_WEEKDAY_ALT = "|".join(sorted(_WEEKDAYS, key=len, reverse=True))
_MONTH_ALT = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DAYPART_ALT = "|".join(sorted(_DAYPARTS, key=len, reverse=True))

# A clock reading: "6", "6:30", "6 PM", "18:00", "6.30 pm".
# `o'clock` is absorbed rather than merely tolerated. Matching the digit and
# stopping leaves the word behind in whatever text becomes the title, which is
# how "remind me at 5 o'clock" ended up titled "O'clock".
_CLOCK = (
    r"(?P<hour>\d{1,2})(?:[:.](?P<minute>\d{2}))?"
    r"(?:\s*o'?\s*clock)?\s*(?P<meridiem>a\.?m\.?|p\.?m\.?)?"
)

# The same, as an optional suffix a date expression may carry: "... at 6 PM",
# "... in the evening". Both spellings are here because people use both.
# Three optional slots in sequence rather than two alternatives, because
# "tomorrow morning at 11" is one phrase and not a choice between two. As an
# alternation the `at` branch could not match — the next word was "morning" —
# so it fell through to the daypart, resolved to 9 AM, and left "at 11
# o'clock" sitting in the title.
#
# The daypart is allowed on either side of the clock, under two names, because
# a pattern may not repeat a group name and people say it both ways: "tomorrow
# morning at 11" and "tomorrow at 11 in the morning".
_AT_CLOCK = (
    rf"(?:\s+(?:in\s+the\s+)?(?P<daypart>{_DAYPART_ALT}))?"
    rf"(?:\s*(?:,\s*)?(?:at|by|around|@)\s*{_CLOCK})?"
    # `\s*`, not `\s+`: `_CLOCK` ends with `\s*` before its optional
    # meridiem, so by the time this slot is reached the space after "at 6"
    # has already been eaten and a required space would never match.
    rf"(?:\s*(?:in\s+the\s+)?(?P<daypart2>{_DAYPART_ALT}))?"
)


# A clock reading that has drifted away from the date it belongs to:
# "remind me that tomorrow I have a meeting with Manoj at 11:00 AM".
#
# `_AT_CLOCK` only reaches a time sitting immediately after the date, which is
# how people usually say it — "tomorrow at 11". But a sentence that puts the
# subject in between says both halves just as plainly, and reading only the
# first half produced the worst possible answer: the app asked "what time
# should I remind you about 'I have a meeting with Manoj at 11:00 AM'?",
# quoting the hour back while asking for it.
#
# The leading preposition is required, and that requirement is the whole
# safety rail. Without it any bare number in the sentence is a candidate, and
# "remind me tomorrow, there are 5 people coming" becomes five o'clock. "at",
# "by", "around" and "@" are the ways people actually introduce a time.
_DETACHED_CLOCK = re.compile(
    rf"\b(?:at|by|around|@)\s*"
    rf"(?P<hour>\d{{1,2}})(?:[:.](?P<minute>\d{{2}}))?"
    rf"(?:\s*o'?\s*clock)?"
    rf"\s*(?P<meridiem>a\.?m\.?|p\.?m\.?)?"
    # `\s*`, not `\s+`, for the same reason `_AT_CLOCK` spells it that way:
    # the optional meridiem above is preceded by `\s*`, which has already
    # eaten the space by the time this slot is reached. A required space here
    # never matches, and "at 11 o'clock in the morning" resolves to eleven
    # while leaving "in the morning" behind in the title.
    rf"(?:\s*(?:in\s+the\s+)?(?P<daypart>{_DAYPART_ALT}))?",
    _FLAGS,
)


@dataclass(frozen=True, slots=True)
class Recurrence:
    """How a repeating reminder repeats.

    Stored as a rule rather than as a list of future instants, for two
    reasons: a rule survives the user editing it ("move it to 5 PM" changes
    one row, not fifty), and the next occurrence is recomputed in the user's
    zone each time it fires, which is what keeps a 9 AM reminder at 9 AM
    across a daylight-saving boundary.
    """

    freq: Frequency
    # "every 2 weeks" is interval 2. Almost always 1.
    interval: int = 1
    # 0 = Monday. Empty for daily and monthly. "Weekdays" is (0, 1, 2, 3, 4).
    by_weekday: tuple[int, ...] = ()
    # Day of the month, for monthly rules. A 31 in a 30-day month clamps to
    # the last day rather than skipping that month entirely.
    by_monthday: int | None = None
    hour: int = DEFAULT_RECURRING_HOUR
    minute: int = 0

    def describe(self) -> str:
        """A phrase a person can check at a glance. English, always."""
        clock = format_clock(self.hour, self.minute)
        if self.freq == "daily":
            every = "Every day" if self.interval == 1 else f"Every {self.interval} days"
            return f"{every} at {clock}"
        if self.freq == "weekly":
            if not self.by_weekday:
                every = "Every week" if self.interval == 1 else f"Every {self.interval} weeks"
                return f"{every} at {clock}"
            if tuple(sorted(self.by_weekday)) == (0, 1, 2, 3, 4):
                return f"Every weekday at {clock}"
            names = ", ".join(_WEEKDAY_NAMES[day] for day in sorted(self.by_weekday))
            every = "Every" if self.interval == 1 else f"Every {self.interval} weeks on"
            return f"{every} {names} at {clock}"
        return f"Every month on the {ordinal(self.by_monthday or 1)} at {clock}"


@dataclass(frozen=True, slots=True)
class ReminderRequest:
    """What the speaker asked for, as far as the rules could tell."""

    action: Action
    # The thing to be reminded about, in English, tidied into a fragment that
    # reads well on a card: "Call Abhilash".
    title: str = ""
    # The first (or only) time it should fire, as a UTC instant. None when the
    # request carried no time — which, for "create", means we must ask.
    due_at: dt.datetime | None = None
    recurrence: Recurrence | None = None
    # For the actions that target an existing reminder: the words the speaker
    # used to describe it ("electricity bill"). Matching is the service's job.
    match_query: str = ""
    # For "snooze ... for 30 minutes".
    snooze_minutes: int | None = None
    # Where to be reminded, in the words that were said: "Aminpur".
    #
    # A place is an answer to "when" and not a decoration on one. "Remind me
    # to meet Rahul near Aminpur" names no time and is not incomplete — it
    # says to be reminded there — so a request carrying this does not come
    # back needing clarification about a clock. That was the bug: the only
    # question the parse could think to ask was what time to use.
    place_text: str = ""
    # The destination of a journey the speaker mentioned: "home".
    #
    # Context, never the trigger, except when it is the only place named.
    # "When I'm going back home, remind me near Aminpur" fires at Aminpur;
    # home says *when* that is expected to happen, and a fence there would go
    # off in the kitchen. No trigger in this product can express "while
    # heading somewhere" — Android's geofencing has no notion of a route — so
    # this is carried as words and shown rather than acted on. See
    # `core/places_said.py`.
    heading_to: str = ""
    # True when the request cannot be acted on safely as it stands.
    needs_clarification: bool = False
    # What to put in front of the user when it cannot. A question, not an error.
    question: str = ""
    # Why the parse landed where it did, for the audit record.
    reason: str = ""
    signals: dict[str, str] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def resolve_zone(timezone: str | None) -> ZoneInfo:
    """The user's zone, or the default when it is missing or unknown.

    Falling back rather than raising is deliberate: a client sending a zone
    this machine's tzdata has never heard of should get a reminder in the
    default zone — and a visible time on the confirmation card to check — not
    a 500.
    """
    for candidate in (timezone, DEFAULT_TIMEZONE):
        if not candidate:
            continue
        try:
            return ZoneInfo(candidate)
        except (ZoneInfoNotFoundError, ValueError):
            continue
    # Only reachable on a host with no IANA database at all, which the
    # `tzdata` dependency exists to prevent. Degrading to UTC keeps reminders
    # firing at a defensible time instead of turning every parse into a 500.
    return ZoneInfo("UTC")


def ordinal(value: int) -> str:
    """1 -> "1st". Used for monthly rules."""
    if 11 <= value % 100 <= 13:
        return f"{value}th"
    suffix = {1: "st", 2: "nd", 3: "rd"}.get(value % 10, "th")
    return f"{value}{suffix}"


def format_clock(hour: int, minute: int) -> str:
    """24-hour internals, 12-hour on screen. "18:00" reads as an error to most
    people in this product's audience; "6:00 PM" does not."""
    suffix = "AM" if hour < 12 else "PM"
    display = hour % 12 or 12
    return f"{display}:{minute:02d} {suffix}"


def to_utc(local: dt.datetime, zone: ZoneInfo) -> dt.datetime:
    """Attach the user's zone to a naive local time, then convert.

    ``fold=0`` picks the first of the two readings when a wall-clock time
    happens twice on a DST fall-back night. Choosing explicitly beats letting
    the platform decide, and the earlier reading is the one a person means.
    """
    return local.replace(tzinfo=zone, fold=0).astimezone(dt.UTC)


def _clock_from(match: re.Match[str]) -> tuple[int, int] | None:
    """The hour and minute a match carried, or None if it carried neither."""
    groups = match.groupdict()
    daypart = groups.get("daypart") or groups.get("daypart2")

    raw_hour = groups.get("hour")
    if not raw_hour:
        # Nothing but a part of the day. "Tomorrow morning" is 9 AM.
        return _DAYPARTS[daypart.lower()] if daypart else None

    # An hour was actually said, so it wins. A part of the day is a rough
    # gesture and a clock reading is not; "tomorrow morning at 11" means
    # eleven, and reading it as nine — which is what returning the daypart
    # first did — is the kind of wrong that is only noticed by missing the
    # thing being remembered.
    hour = int(raw_hour)
    minute = int(groups.get("minute") or 0)
    meridiem = (groups.get("meridiem") or "").replace(".", "").lower()
    part = daypart.lower() if daypart else ""

    if meridiem == "pm" and hour < 12:
        hour += 12
    elif meridiem == "am" and hour == 12:
        hour = 0
    elif not meridiem and part and 1 <= hour <= 12:
        # The part of the day says which half of the clock is meant, which is
        # better evidence than any default: "morning at 6" is 6 AM even
        # though a bare "at 6" would be read as the evening.
        if part in ("afternoon", "evening", "night") and hour < 12:
            hour += 12
        elif part == "morning" and hour == 12:
            hour = 0
    elif not meridiem and 1 <= hour <= 7:
        # "at 6" with no AM/PM, in a reminder, overwhelmingly means the
        # evening — nobody says "remind me at 6" meaning 6 AM without saying
        # "AM". Hours 8 to 12 are left alone: "at 10" is genuinely ambiguous,
        # and the confirmation card is about to show which reading we took.
        hour += 12

    if hour > 23 or minute > 59:
        return None
    return hour, minute


def _clamp_to_month(year: int, month: int, day: int) -> dt.date:
    """The 31st of a 30-day month is the 30th, not a skipped month.

    A monthly reminder set on the 31st must still fire in February. Clamping
    to the last day is what every calendar application does, and skipping is
    the behaviour users report as "it stopped working".
    """
    first_of_next = dt.date(year + 1, 1, 1) if month == 12 else dt.date(year, month + 1, 1)
    last_day = (first_of_next - dt.timedelta(days=1)).day
    return dt.date(year, month, min(day, last_day))


# ---------------------------------------------------------------------------
# Recurrence: when does this fire next
# ---------------------------------------------------------------------------
def next_occurrence(
    rule: Recurrence, *, after: dt.datetime, zone: ZoneInfo, inclusive: bool = False
) -> dt.datetime:
    """The first firing of ``rule`` strictly after ``after``.

    Computed by walking local calendar days rather than by adding a fixed
    number of hours, which is the whole point: across a DST change the
    interval between two 9 AM firings is 23 or 25 hours, not 24, and only a
    calendar walk gets that right.
    """
    local_after = after.astimezone(zone)
    start = local_after.date()

    def at_clock(day: dt.date) -> dt.datetime:
        return to_utc(dt.datetime.combine(day, dt.time(rule.hour, rule.minute)), zone)

    def acceptable(candidate: dt.datetime) -> bool:
        return candidate >= after if inclusive else candidate > after

    if rule.freq == "daily":
        step = max(1, rule.interval)
        # Bounded rather than while-True: a malformed rule must not spin.
        for offset in range(0, MAX_HORIZON_DAYS + step, step):
            candidate = at_clock(start + dt.timedelta(days=offset))
            if acceptable(candidate):
                return candidate
        return at_clock(start + dt.timedelta(days=step))

    if rule.freq == "weekly":
        wanted = set(rule.by_weekday) or {local_after.weekday()}
        for offset in range(0, MAX_HORIZON_DAYS):
            day = start + dt.timedelta(days=offset)
            if day.weekday() not in wanted:
                continue
            if rule.interval > 1:
                # Whole weeks from the week the rule started counting, so
                # "every 2 weeks on Tuesday" does not drift to consecutive
                # Tuesdays after the first fire.
                weeks_apart = (day - start).days // 7
                if weeks_apart % rule.interval:
                    continue
            candidate = at_clock(day)
            if acceptable(candidate):
                return candidate
        return at_clock(start + dt.timedelta(days=7))

    # Monthly.
    day_of_month = rule.by_monthday or local_after.day
    year, month = local_after.year, local_after.month
    for _ in range(0, 120):
        candidate = at_clock(_clamp_to_month(year, month, day_of_month))
        if acceptable(candidate):
            return candidate
        month += rule.interval
        while month > 12:
            month -= 12
            year += 1
    return at_clock(_clamp_to_month(year, month, day_of_month))


# ---------------------------------------------------------------------------
# Recurrence: recognising one in the text
# ---------------------------------------------------------------------------
_EVERY_WEEKDAYS = re.compile(
    rf"\b(?:every\s+)?(?:week\s*days?|on\s+week\s*days?|monday\s+to\s+friday){_AT_CLOCK}",
    _FLAGS,
)
_EVERY_WEEKDAY_NAMED = re.compile(
    # \b after each weekday is load-bearing: "mon" is a key in the table, so
    # without it "every month at 10 AM" matches "every mon" and becomes a
    # weekly Monday rule with "th at 10 AM" left over.
    rf"\bevery\s+(?P<weekday>{_WEEKDAY_ALT})\b(?:\s*(?:,|and|&)\s*(?P<weekday2>{_WEEKDAY_ALT})\b)?"
    rf"{_AT_CLOCK}",
    _FLAGS,
)
_EVERY_DAY = re.compile(rf"\b(?:every\s*day|daily|each\s+day){_AT_CLOCK}", _FLAGS)
_EVERY_N = re.compile(
    rf"\bevery\s+(?P<count>\d+)\s+(?P<unit>day|week|month)s?{_AT_CLOCK}",
    _FLAGS,
)
_EVERY_MONTH = re.compile(
    rf"\b(?:every\s+month|monthly|each\s+month)"
    rf"(?:\s+on\s+the\s+(?P<monthday>\d{{1,2}})(?:st|nd|rd|th)?)?{_AT_CLOCK}",
    _FLAGS,
)
_MONTHLY_ON = re.compile(
    rf"\bon\s+the\s+(?P<monthday>\d{{1,2}})(?:st|nd|rd|th)?\s+of\s+(?:every|each)\s+month{_AT_CLOCK}",
    _FLAGS,
)
_EVERY_WEEK = re.compile(rf"\b(?:every\s+week|weekly){_AT_CLOCK}", _FLAGS)


def _match_recurrence(text: str) -> tuple[Recurrence, re.Match[str]] | None:
    """Find a repeat rule, or None.

    Ordered most specific first. "Every weekday" has to beat "every day", and
    "on the 5th of every month" has to beat the bare monthly form, or the
    looser pattern eats the qualifier and the rule comes out wrong.
    """
    match = _EVERY_WEEKDAYS.search(text)
    if match:
        clock = _clock_from(match) or (DEFAULT_RECURRING_HOUR, 0)
        return Recurrence(
            "weekly", by_weekday=(0, 1, 2, 3, 4), hour=clock[0], minute=clock[1]
        ), match

    match = _MONTHLY_ON.search(text)
    if match:
        clock = _clock_from(match) or (DEFAULT_RECURRING_HOUR, 0)
        monthday = int(match.group("monthday"))
        if 1 <= monthday <= 31:
            return (
                Recurrence("monthly", by_monthday=monthday, hour=clock[0], minute=clock[1]),
                match,
            )

    match = _EVERY_WEEKDAY_NAMED.search(text)
    if match:
        clock = _clock_from(match) or (DEFAULT_RECURRING_HOUR, 0)
        days = [_WEEKDAYS[match.group("weekday").lower()]]
        if match.group("weekday2"):
            days.append(_WEEKDAYS[match.group("weekday2").lower()])
        return (
            Recurrence(
                "weekly", by_weekday=tuple(sorted(set(days))), hour=clock[0], minute=clock[1]
            ),
            match,
        )

    match = _EVERY_N.search(text)
    if match:
        clock = _clock_from(match) or (DEFAULT_RECURRING_HOUR, 0)
        count = max(1, int(match.group("count")))
        unit = match.group("unit").lower()
        freq: Frequency = "daily" if unit == "day" else "weekly" if unit == "week" else "monthly"
        return Recurrence(freq, interval=count, hour=clock[0], minute=clock[1]), match

    match = _EVERY_MONTH.search(text)
    if match:
        clock = _clock_from(match) or (DEFAULT_RECURRING_HOUR, 0)
        raw_day = match.group("monthday")
        optional_monthday = int(raw_day) if raw_day else None
        return (
            Recurrence("monthly", by_monthday=optional_monthday, hour=clock[0], minute=clock[1]),
            match,
        )

    match = _EVERY_DAY.search(text)
    if match:
        clock = _clock_from(match) or (DEFAULT_RECURRING_HOUR, 0)
        return Recurrence("daily", hour=clock[0], minute=clock[1]), match

    match = _EVERY_WEEK.search(text)
    if match:
        clock = _clock_from(match) or (DEFAULT_RECURRING_HOUR, 0)
        return Recurrence("weekly", hour=clock[0], minute=clock[1]), match

    return None


# ---------------------------------------------------------------------------
# One-off times
# ---------------------------------------------------------------------------
# "in 30 minutes", "after 10 minutes", "after an hour".
#
# Both prepositions, because both are ordinary English and Indian English
# leans on "after" — "remind me after 10 minutes" is at least as common as
# "in 10 minutes", and it read as no time at all. The word was then left in
# the title, so the card was called "After 10 minutes that I have a call with
# a client" and the app asked when to fire it.
#
# "after" cannot swallow "day after tomorrow": what follows it here must be a
# number or "a"/"an"/"half an", and "tomorrow" is none of those.
_IN_DURATION = re.compile(
    r"\b(?:in|after)\s+(?:(?P<count>\d+)|(?P<word>a|an|half\s+an))\s*"
    rf"(?P<unit>minute|min|hour|hr|day|week)s?\b{_AT_CLOCK}",
    _FLAGS,
)
_RELATIVE_DAY = re.compile(
    rf"\b(?P<day>today|tonight|tomorrow|tmrw|day\s+after\s+tomorrow){_AT_CLOCK}",
    _FLAGS,
)
_NAMED_WEEKDAY = re.compile(
    # \b for the same reason as above — "mon" must not match inside "month".
    rf"\b(?:on\s+)?(?:(?P<next>next|this|coming)\s+)?(?P<weekday>{_WEEKDAY_ALT})\b{_AT_CLOCK}",
    _FLAGS,
)
_MONTH_DAY = re.compile(
    rf"\b(?:on\s+)?(?P<month>{_MONTH_ALT})\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)?{_AT_CLOCK}",
    _FLAGS,
)
_DAY_MONTH = re.compile(
    rf"\b(?:on\s+)?(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<month>{_MONTH_ALT}){_AT_CLOCK}",
    _FLAGS,
)
# "for" belongs here as well as "at": "set a reminder for 9 AM" is how people
# phrase it. Safe because the duration pattern has already had its turn, so a
# bare number here cannot be the length of something.
_BARE_CLOCK = re.compile(rf"\b(?:at|by|around|for|@)\s*{_CLOCK}", _FLAGS)
_BARE_DAYPART = re.compile(rf"\b(?:this|in\s+the)\s+(?P<daypart>{_DAYPART_ALT})\b", _FLAGS)

_MINUTES_PER_UNIT = {"minute": 1, "min": 1, "hour": 60, "hr": 60, "day": 1440, "week": 10080}


@dataclass(frozen=True, slots=True)
class _When:
    """A time expression found in the text.

    ``due_at`` of None means a *date* was recognised but it carried no clock
    reading — "remind me tomorrow". That is a different outcome from finding
    nothing at all, and keeping them apart is what lets the caller cut the
    word "tomorrow" out of the title and ask only for the missing hour,
    instead of offering to remind the user to "Tomorrow".
    """

    due_at: dt.datetime | None
    span: tuple[int, int]
    label: str
    # A clock found away from the date, when the two were not said together.
    # Carried separately because the two halves are not contiguous and both
    # have to be cut out of the title — "tomorrow" and "at 11:00 AM" with a
    # meeting in between.
    extra_span: tuple[int, int] | None = None


def _without(text: str, *spans: tuple[int, int] | None) -> str:
    """The text with each span cut out, replaced by a single space.

    Right to left, so an earlier cut cannot shift the indices of a later one.
    Used for the title: whatever the reader recognised as the time has no
    business appearing in what the card says.
    """
    for start, end in sorted((s for s in spans if s is not None), reverse=True):
        text = text[:start] + " " + text[end:]
    return text


def _clock_said_elsewhere(
    text: str, *, skip: tuple[int, int]
) -> tuple[tuple[int, int], tuple[int, int]] | None:
    """A clock reading somewhere else in the same breath, and where it sits.

    Called only when a date was recognised without one beside it. ``skip`` is
    the span the date occupies, so the search cannot re-read the date's own
    digits as the hour.

    Scoped to a single string by design, and the scope is load-bearing. The
    caller passes only the *request* — what came after "remind me" — never the
    subject said before it. That is what keeps "I have a client meeting at
    11:15, will you remind me tomorrow?" asking for an hour instead of
    assuming the meeting's: there, the clock is in the subject, the speaker
    engaged with when to be reminded and answered half of it, and inventing
    the other half would be a guess. Here both halves are in the instruction.
    """
    for match in _DETACHED_CLOCK.finditer(text):
        start, end = match.span()
        if start < skip[1] and skip[0] < end:
            continue  # overlaps the date itself
        clock = _clock_from(match)
        if clock is not None:
            return clock, match.span()
    return None


def _match_one_off(text: str, *, now: dt.datetime, zone: ZoneInfo) -> _When | None:
    """Find a single firing time, or None if the text holds no date at all."""
    local_now = now.astimezone(zone)

    # "in 30 minutes" — relative to now, so no clock reading is involved.
    match = _IN_DURATION.search(text)
    if match:
        unit = match.group("unit").lower()
        word = (match.group("word") or "").lower()
        if word.startswith("half"):
            minutes = 30 if unit in ("hour", "hr") else 0
        elif word:
            minutes = _MINUTES_PER_UNIT[unit]
        else:
            minutes = int(match.group("count")) * _MINUTES_PER_UNIT[unit]
        if minutes > 0:
            landing = now + dt.timedelta(minutes=minutes)
            clock = _clock_from(match)
            if clock is not None and unit in ("day", "week"):
                # "In 3 days at 10 AM" names a day *and* an hour. Counting
                # days from now and keeping the current time of day would
                # land at whatever o'clock it happens to be, ignoring half
                # of what was said. Minutes and hours are left alone: "in
                # 2 hours at 10 AM" is not a sentence anyone means.
                landing = to_utc(
                    dt.datetime.combine(landing.astimezone(zone).date(), dt.time(*clock)), zone
                )
            return _When(landing, match.span(), "relative duration")

    # "tomorrow at 10 AM", "tonight", "today at 8 PM".
    match = _RELATIVE_DAY.search(text)
    if match:
        word = re.sub(r"\s+", " ", match.group("day").lower())
        offset = 0 if word in ("today", "tonight") else 2 if word.startswith("day after") else 1
        clock = _clock_from(match)
        if clock is None and word == "tonight":
            clock = _DAYPARTS["tonight"]
        elsewhere = None
        if clock is None:
            # Nothing beside the day. Before giving up, look for a clock
            # further along the same instruction — "tomorrow I have a meeting
            # with Manoj at 11:00 AM" says both, with the subject in between.
            elsewhere = _clock_said_elsewhere(text, skip=match.span())
        if clock is None and elsewhere is None:
            # "Remind me tomorrow to call the bank" — the day is known, the
            # hour is not, and picking one silently is exactly the guess this
            # module refuses to make.
            return _When(None, match.span(), f"relative day ({word}), no clock")
        extra_span = None
        if clock is None and elsewhere is not None:
            clock, extra_span = elsewhere
        assert clock is not None
        day = local_now.date() + dt.timedelta(days=offset)
        return _When(
            to_utc(dt.datetime.combine(day, dt.time(*clock)), zone),
            match.span(),
            f"relative day ({word})",
            extra_span,
        )

    # "Friday at 6 PM", "next Monday at 9 AM".
    match = _NAMED_WEEKDAY.search(text)
    if match:
        target = _WEEKDAYS[match.group("weekday").lower()]
        clock = _clock_from(match)
        extra_span = None
        if clock is None:
            # "On Friday I have a review at 4 PM" — same shape as the day
            # branch above, same reading.
            elsewhere = _clock_said_elsewhere(text, skip=match.span())
            if elsewhere is None:
                return _When(None, match.span(), "named weekday, no clock")
            clock, extra_span = elsewhere
        ahead = (target - local_now.weekday()) % 7
        candidate_day = local_now.date() + dt.timedelta(days=ahead)
        candidate = to_utc(dt.datetime.combine(candidate_day, dt.time(*clock)), zone)
        qualifier = (match.group("next") or "").lower()
        if qualifier == "next":
            # "Next Monday" said on a Sunday means tomorrow week, not
            # tomorrow. Pushing a whole week out whenever the plain reading
            # lands inside the next seven days matches how people use it.
            candidate = to_utc(
                dt.datetime.combine(candidate_day + dt.timedelta(days=7), dt.time(*clock)), zone
            )
        elif candidate <= now:
            candidate = to_utc(
                dt.datetime.combine(candidate_day + dt.timedelta(days=7), dt.time(*clock)), zone
            )
        return _When(candidate, match.span(), "named weekday", extra_span)

    # "on September 25 at 6 PM" and "on 25 September at 6 PM".
    for pattern, label in ((_MONTH_DAY, "month and day"), (_DAY_MONTH, "day and month")):
        match = pattern.search(text)
        if not match:
            continue
        month = _MONTHS[match.group("month").lower()]
        monthday = int(match.group("day"))
        clock = _clock_from(match)
        extra_span = None
        if clock is None:
            # "On 25 September I fly out at 6 PM" — the date and the hour are
            # both said, with the subject sitting between them.
            elsewhere = _clock_said_elsewhere(text, skip=match.span())
            if elsewhere is None:
                return _When(None, match.span(), f"{label}, no clock")
            clock, extra_span = elsewhere
        try:
            candidate_day = dt.date(local_now.year, month, monthday)
        except ValueError:
            # "February 30". Not a date, so not a reminder.
            return _When(None, match.span(), f"{label}, impossible date")
        candidate = to_utc(dt.datetime.combine(candidate_day, dt.time(*clock)), zone)
        if candidate <= now:
            # A date already past this year means next year — "remind me on
            # January 3" said in December is three weeks away, not eleven
            # months behind.
            try:
                candidate_day = dt.date(local_now.year + 1, month, monthday)
            except ValueError:
                return _When(None, match.span(), f"{label}, impossible date")
            candidate = to_utc(dt.datetime.combine(candidate_day, dt.time(*clock)), zone)
        return _When(candidate, match.span(), label, extra_span)

    # "at 8 PM" on its own: today if it is still ahead, otherwise tomorrow.
    match = _BARE_CLOCK.search(text)
    if match:
        clock = _clock_from(match)
        if clock is not None:
            candidate = to_utc(dt.datetime.combine(local_now.date(), dt.time(*clock)), zone)
            rolled = False
            if candidate <= now:
                candidate = to_utc(
                    dt.datetime.combine(local_now.date() + dt.timedelta(days=1), dt.time(*clock)),
                    zone,
                )
                rolled = True
            return _When(
                candidate,
                match.span(),
                "clock time (tomorrow)" if rolled else "clock time (today)",
            )

    # "this evening", "in the morning".
    match = _BARE_DAYPART.search(text)
    if match:
        clock = _DAYPARTS[match.group("daypart").lower()]
        candidate = to_utc(dt.datetime.combine(local_now.date(), dt.time(*clock)), zone)
        if candidate <= now:
            candidate = to_utc(
                dt.datetime.combine(local_now.date() + dt.timedelta(days=1), dt.time(*clock)), zone
            )
        return _When(candidate, match.span(), "part of day")

    return None


# ---------------------------------------------------------------------------
# Titles
# ---------------------------------------------------------------------------
# Everything that introduces the subject of a reminder, stripped from the
# front of whatever text is left once the time has been cut out.
_TITLE_LEAD = re.compile(
    r"^(?:that\s+i\s+(?:have\s+to|need\s+to|should)|to|about|of|for|that|i\s+(?:have\s+to|need\s+to|should))\b",
    _FLAGS,
)
# A day word left stranded at the front, when the time was expressed some
# other way in the same sentence. "Remind me today after 10 minutes that I
# have a call with a client" is answered by the duration, so "after 10
# minutes" is what gets cut — and "today" survives into the title, which then
# reads "Today that I have a call with a client".
#
# Only stripped when what follows is plainly the rest of the instruction, so
# a title the speaker actually began with a day word keeps it. "About today's
# standup" must not become "'s standup", and a reminder genuinely called
# "Tomorrow's release" must stay named that.
_STRANDED_DAY = re.compile(
    r"^(?:today|tonight|tomorrow|tmrw)\b(?=\s+(?:that|to|about|i)\b|\s*$)",
    _FLAGS,
)
# Noise people open a sentence with before getting to the point. Speech
# translation reproduces it faithfully — "Ah, remind me...", "So remind
# me...", "Umm okay remind me..." — and a fixed list of openers is never
# complete, which is why a generic short run ending in a comma is allowed
# too.
_LEAD_FILLER = r"(?:hey|hi|ok|okay|so|well|um+|uh+|ah+|yeah|yep|right|alright|please)\s*,?\s*"

_REMIND_LEAD = re.compile(
    # Still anchored at the start, deliberately. Unanchoring would let the
    # bare word "reminder" match anywhere — and "cancel my electricity bill
    # reminder" would then read as a *creation* lead, which is what the
    # cancel branch checks this pattern to rule out. Filler is skipped over;
    # the reminder verb still has to be the first real thing said.
    rf"^\s*(?:[^,.!?]{{0,24}},\s*)?(?:{_LEAD_FILLER})*"
    r"(?:(?:can\s+you|could\s+you|would\s+you)\s+)?(?:please\s+)?"
    r"(?:remind(?:\s+me)?|set(?:\s+up)?\s+(?:a|an|the)?\s*reminder|create\s+(?:a|an)?\s*reminder"
    r"|add\s+(?:a|an)?\s*reminder|make\s+(?:a|an)?\s*reminder|reminder)\b",
    _FLAGS,
)
_TRAILING_FILLER = re.compile(r"\b(?:please|thanks|thank\s+you|ok|okay)\b\s*$", _FLAGS)

#: The same words at the front of a title.
#:
#: `_LEAD_FILLER` already lists them, but only inside `_REMIND_LEAD` — so
#: filler was skipped on the way to finding "remind me" and left in place
#: when there was no "remind me" to find. "ok, call the bank" titled as "Ok,
#: call the bank", which reads as the product repeating you back at yourself.
#:
#: Visible now rather than latent, because a bare phrase is a task: that
#: sentence used to come back `unknown` and never reached a title at all.
_LEADING_FILLER = re.compile(rf"^(?:{_LEAD_FILLER})+", _FLAGS)

# The other way round: the thing to be reminded about is said first, and the
# request comes last — "I have a client meeting at 11:15. Will you remind me
# tomorrow?". ``core.intent`` carries the same two shapes for routing, because
# people put the instruction wherever it falls out of the sentence.
#
# Only consulted when the instruction-first form did not match, so "remind me
# to X" is never read this way.
_REMIND_TRAILING = re.compile(
    # A clause boundary, so the verb is a request and not a word inside the
    # content being described.
    r"(?:^|[.!?;,]\s*|\s+)"
    r"(?:(?:can|could|will|would)\s+you\s+)?(?:please\s+)?"
    # "reminder" cannot match the bare `remind` branch: \b fails against the
    # following "e", which is why the longer form is spelled out first.
    r"(?:remind\s+me|set\s+(?:up\s+)?(?:a|an|the)?\s*reminder|remind)\b"
    r"(?P<tail>.*)$",
    _FLAGS,
)


def clean_title(raw: str) -> str:
    """Tidy the leftover text into something that reads well on a card.

    Minimal on purpose — capitalise, trim, drop the connective that introduced
    it. No rewording: the meaning came from a translation model upstream and
    this must not second-guess it, for the same reason ``intent.polish`` does
    not.
    """
    cleaned = re.sub(r"\s+", " ", raw or "").strip(_EDGE)
    # Two passes: "remind me to about the bill" leaves "to about the bill"
    # once the time is cut, and one strip only removes "to".
    # The day word goes first, because stripping it exposes the connective
    # behind it — "today that I have a call" has to lose both, in that order.
    cleaned = _STRANDED_DAY.sub("", cleaned, count=1).strip(_EDGE)
    for _ in range(2):
        cleaned = _TITLE_LEAD.sub("", cleaned, count=1).strip(_EDGE)
    cleaned = _TRAILING_FILLER.sub("", cleaned).strip(_EDGE)
    cleaned = _LEADING_FILLER.sub("", cleaned).strip(_EDGE)
    # "about the team meeting" has lost its "about" by now and reads as "the
    # team meeting". An article that opens a card title is noise — every other
    # reminder on the list starts with a verb or a noun.
    cleaned = re.sub(r"^(?:the|a|an)\s+", "", cleaned, count=1, flags=_FLAGS).strip(_EDGE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(_EDGE)
    if not cleaned:
        return ""
    if cleaned[0].islower():
        cleaned = cleaned[0].upper() + cleaned[1:]
    return cleaned[:MAX_TITLE_LENGTH]


# ---------------------------------------------------------------------------
# Management actions
# ---------------------------------------------------------------------------
_LIST_TODAY = re.compile(
    r"\b(?:what|which|show|list|any|do\s+i\s+have)\b.{0,40}?\breminders?\b.{0,20}?\btoday\b"
    r"|\breminders?\b.{0,20}?\bfor\s+today\b"
    r"|\btoday'?s\s+reminders?\b",
    _FLAGS,
)
_LIST_UPCOMING = re.compile(
    r"\b(?:show|list|what|which|see)\b.{0,40}?\b(?:upcoming|next|future|all|my)\s+reminders?\b"
    r"|\bupcoming\s+reminders?\b"
    r"|\breminders?\b.{0,20}?\b(?:coming\s+up|this\s+week)\b",
    _FLAGS,
)
_CANCEL = re.compile(
    r"\b(?:cancel|delete|remove|drop|forget|get\s+rid\s+of)\b\s+(?:my\s+|the\s+|that\s+|this\s+)?"
    r"(?P<query>.*?)\s*(?:reminder|alarm)?\s*$",
    _FLAGS,
)
_COMPLETE = re.compile(
    r"\b(?:mark|set)\b\s+(?:my\s+|the\s+|that\s+|this\s+)?(?P<query>.*?)\s*"
    r"(?:reminder)?\s*\bas\s+(?:done|complete|completed|finished)\b"
    r"|\b(?:i\s+)?(?:have\s+)?(?:done|completed|finished)\b\s+(?:my\s+|the\s+)?(?P<query2>.*?)"
    r"\s*reminder\b",
    _FLAGS,
)
# Split in two on purpose. A single pattern with an optional trailing
# duration lets the lazy query group win the race and swallow "for 30
# minutes" whole, which is how "snooze for 30 minutes" ends up searching for
# a reminder named "30 minutes" and snoozing nothing.
_SNOOZE = re.compile(r"\bsnooze\b\s*(?P<query>.*?)\s*$", _FLAGS)
_SNOOZE_FOR = re.compile(
    r"\b(?:for|by)\s+(?P<count>\d+)\s*(?P<unit>minute|min|hour|hr)s?\b", _FLAGS
)
_RESCHEDULE = re.compile(
    r"\b(?:move|reschedule|change|shift|push|postpone)\b\s+(?:my\s+|the\s+|that\s+|this\s+)?"
    r"(?P<query>.*?)\s*(?:reminder)?\s*\b(?:to|until|till)\b\s*(?P<when>.+?)\s*$",
    _FLAGS,
)
_PAUSE = re.compile(
    r"\b(?:pause|stop|hold)\b\s+(?:my\s+|the\s+|that\s+|this\s+)?(?P<query>.*?)\s*"
    r"(?:recurring\s+)?reminders?\b",
    _FLAGS,
)
_RESUME = re.compile(
    r"\b(?:resume|restart|unpause|re-?enable|turn\s+back\s+on)\b\s+"
    r"(?:my\s+|the\s+|that\s+|this\s+)?(?P<query>.*?)\s*(?:recurring\s+)?reminders?\b",
    _FLAGS,
)

# Words that are scaffolding around the thing being named, not part of it.
_QUERY_NOISE = re.compile(
    r"\b(?:my|the|a|an|that|this|reminder|reminders|alarm|please|for|about)\b",
    _FLAGS,
)


def clean_query(raw: str) -> str:
    """What the speaker called the reminder, with the scaffolding removed.

    "my electricity bill reminder" becomes "electricity bill". The service
    matches this against titles; it is a search string, never an identifier.
    """
    cleaned = _QUERY_NOISE.sub(" ", raw or "")
    return re.sub(r"\s+", " ", cleaned).strip(_EDGE)


# ---------------------------------------------------------------------------
# The entry point
# ---------------------------------------------------------------------------
def parse(
    text: str,
    *,
    now: dt.datetime | None = None,
    timezone: str | None = None,
) -> ReminderRequest:
    """Read a reminder request, or say what is missing.

    ``now`` is injectable so the whole grammar can be tested against a fixed
    clock — "tomorrow at 10 AM" is only checkable if the test controls today.
    """
    zone = resolve_zone(timezone)
    moment = (now or dt.datetime.now(dt.UTC)).astimezone(dt.UTC)
    raw = re.sub(r"\s+", " ", (text or "")).strip()

    if not raw:
        return ReminderRequest(
            action="unknown",
            reason="nothing was said",
            needs_clarification=True,
            question="What would you like to be reminded about?",
        )

    # Reading the list first matters: "show my reminders for today" contains
    # no creation verb, but "remind me" matches a query pattern loosely enough
    # that order is the cheapest way to keep them apart.
    if _LIST_TODAY.search(raw):
        return ReminderRequest(action="list_today", reason="asked for today's reminders")
    if _LIST_UPCOMING.search(raw):
        return ReminderRequest(action="list_upcoming", reason="asked for upcoming reminders")

    management = _parse_management(raw, now=moment, zone=zone)
    if management is not None:
        return management

    return _parse_create(raw, now=moment, zone=zone)


def _parse_management(raw: str, *, now: dt.datetime, zone: ZoneInfo) -> ReminderRequest | None:
    """The actions that operate on a reminder that already exists."""
    match = _SNOOZE.search(raw)
    if match:
        tail = match.group("query") or ""
        minutes: int | None = None
        duration = _SNOOZE_FOR.search(tail)
        if duration:
            unit = duration.group("unit").lower()
            minutes = int(duration.group("count")) * (60 if unit in ("hour", "hr") else 1)
            # Cut the duration out before reading what was named, so the
            # words describing *how long* cannot be mistaken for the words
            # describing *which reminder*.
            tail = tail[: duration.start()] + " " + tail[duration.end() :]
        return ReminderRequest(
            action="snooze",
            match_query=clean_query(tail),
            snooze_minutes=minutes,
            reason="asked to snooze",
        )

    match = _RESCHEDULE.search(raw)
    if match:
        when = match.group("when") or ""
        found = _match_one_off(when, now=now, zone=zone)
        if found is None or found.due_at is None:
            # "Move my meeting reminder to 5 PM" leaves "5 PM" on its own,
            # with the preposition consumed by the pattern that found it.
            # A bare clock reading needs an "at" to be recognised, so put one
            # back rather than teaching the general grammar to treat every
            # loose number as a time.
            found = _match_one_off(f"at {when}", now=now, zone=zone)
        query = clean_query(match.group("query"))
        if found is None or found.due_at is None:
            return ReminderRequest(
                action="reschedule",
                match_query=query,
                needs_clarification=True,
                question="What time should I move it to?",
                reason="reschedule with no readable time",
            )
        return ReminderRequest(
            action="reschedule",
            match_query=query,
            due_at=found.due_at,
            reason=f"asked to reschedule ({found.label})",
        )

    match = _COMPLETE.search(raw)
    if match:
        query = match.group("query") or match.group("query2") or ""
        return ReminderRequest(
            action="complete", match_query=clean_query(query), reason="asked to complete"
        )

    match = _PAUSE.search(raw)
    if match:
        return ReminderRequest(
            action="pause", match_query=clean_query(match.group("query")), reason="asked to pause"
        )

    match = _RESUME.search(raw)
    if match:
        return ReminderRequest(
            action="resume", match_query=clean_query(match.group("query")), reason="asked to resume"
        )

    # Cancel is last of the management shapes: its verb list is the broadest,
    # and letting it run earlier would swallow "delete ... and remind me".
    if not _REMIND_LEAD.search(raw):
        match = _CANCEL.search(raw)
        if match:
            return ReminderRequest(
                action="cancel",
                match_query=clean_query(match.group("query")),
                reason="asked to cancel",
            )

    return None


#: Words that start a question rather than a task.
#:
#: Deliberately short and anchored to the *start* of the sentence. "Call the
#: bank about what they charged" contains "what" and is plainly a task, so a
#: list matched anywhere would refuse the thing this is meant to allow.
_ASKING = re.compile(
    r"^\s*(what|which|when|where|who|whose|why|how|is|are|do|does|did|can|could|"
    r"will|would|should|show|list|tell me)\b",
    _FLAGS,
)


def _reads_as_a_question(raw: str) -> bool:
    """Whether this is somebody asking rather than somebody noting.

    Two signals, and a question mark alone is not enough to rely on: people
    do not punctuate what they type into a task box. The leading word is what
    carries it.
    """
    text = (raw or "").strip()
    if not text:
        return False
    return text.endswith("?") or _ASKING.search(text) is not None


def _parse_create(raw: str, *, now: dt.datetime, zone: ZoneInfo) -> ReminderRequest:
    """ "Remind me tomorrow at 10 AM to call Abhilash"."""
    lead = _REMIND_LEAD.search(raw)
    # Whatever was said *before* the request. Empty for the instruction-first
    # shape, which carries its subject after the verb instead.
    said_first = ""

    if lead is not None:
        remainder = raw[lead.end() :].strip(_EDGE)
    else:
        # "I have a client meeting at 11:15. Will you remind me tomorrow?"
        trailing = _REMIND_TRAILING.search(raw)
        if trailing is None:
            # No "remind me" anywhere, which is most of what people type.
            #
            # "Call the bank" is the commonest thing to put in a task box and
            # it came back `unknown` — the client then said it did not sound
            # like a reminder and suggested the longer phrasing. The product
            # asking somebody to talk to it in its own words, about a task it
            # had understood perfectly.
            #
            # So the whole sentence becomes the remainder and everything
            # below runs over it unchanged: the clock, the date, the
            # recurrence, the place. That matters more than it looks —
            # returning a task here directly was the first attempt, and it
            # silently threw away the timing in "Call the bank at 6", "Call
            # the bank tomorrow" and "Pay the rent every month on the 5th",
            # turning three precise requests into three vague ones.
            #
            # What falls out the bottom with no time and no place is a task.
            # Which is the point: one rule for typed and spoken, and a
            # recorded "I need to call the bank" has always produced exactly
            # that.
            #
            # Two things are refused here rather than further down, because
            # by then the text has been through the clock and the date and
            # the answer is no longer "this was not a task" but a question
            # about one.
            #
            # A question. `_parse_management` catches the listing phrasings
            # it knows; this is the backstop for the rest. "What is on
            # today?" reaching the time parser comes out as a reminder
            # called "What is on", asking which hour — a worse answer than
            # not understanding, because it leaves a row behind.
            #
            # And filler. `clean_title` strips punctuation and the stock
            # phrases, so "ok" and "thanks" reduce to nothing; a task called
            # "ok" is not what anybody typing that wanted.
            if _reads_as_a_question(raw) or not clean_title(raw):
                return ReminderRequest(
                    action="unknown",
                    title="",
                    reason="a question or filler rather than a task",
                )
            remainder = raw.strip(_EDGE)
        else:
            remainder = (trailing.group("tail") or "").strip(_EDGE)
            said_first = raw[: trailing.start()].strip(_EDGE)

    # Recurrence first: "every Monday at 9 AM" contains "Monday at 9 AM", and
    # reading the one-off inside it would produce a single reminder next
    # Monday that never repeats.
    recurrence: Recurrence | None = None
    due_at: dt.datetime | None = None
    span: tuple[int, int] | None = None
    # A clock said apart from its date — "tomorrow ... at 11:00 AM". Cut from
    # the title alongside the date, or the card keeps the hour in its name.
    extra_span: tuple[int, int] | None = None
    label = ""
    # True when a date was recognised but no hour came with it, so the
    # question can ask for the missing half rather than starting over.
    partial_date = False

    found_rule = _match_recurrence(remainder)
    if found_rule is not None:
        recurrence, rule_match = found_rule
        span = rule_match.span()
        label = f"recurrence ({recurrence.freq})"
        due_at = next_occurrence(recurrence, after=now, zone=zone)
    else:
        found_time = _match_one_off(remainder, now=now, zone=zone)
        if found_time is not None:
            due_at, span, label = found_time.due_at, found_time.span, found_time.label
            extra_span = found_time.extra_span
            partial_date = found_time.due_at is None

    # Where in the subject a time was found, when the request itself carried
    # none. Cut out of the title, the same way a time is cut from the tail.
    subject_span: tuple[int, int] | None = None
    subject_extra: tuple[int, int] | None = None

    if due_at is None and not partial_date and recurrence is None and said_first:
        # "I have a meeting with Rahul tomorrow at 11, remind me of that."
        #
        # The tail is "of that" — scaffolding with no time in it at all — so
        # the only clock in the sentence is the one in the subject, and it is
        # plainly the one meant.
        #
        # `partial_date` is what keeps this narrow, and the distinction is
        # the whole point. "I have a client meeting at 11:15, will you remind
        # me tomorrow?" names a day *as the request*: the speaker engaged
        # with when to be reminded and gave half an answer, so the honest
        # reply is to ask for the other half rather than to assume the
        # meeting's hour. Only a request that named no time whatsoever falls
        # back to the subject.
        #
        # Without this the whole sentence became the title and the app asked
        # "when should I remind you about 'I have a meeting with Rahul
        # tomorrow at 11'?" — quoting the answer back while asking for it.
        fallback = _match_one_off(said_first, now=now, zone=zone)
        if fallback is not None and fallback.due_at is not None:
            due_at = fallback.due_at
            subject_span = fallback.span
            subject_extra = fallback.extra_span
            label = f"{fallback.label} (from the subject)"
            partial_date = False

    if said_first:
        # The subject was stated before the request, so that is the title —
        # less whichever part of it turned out to be the time.
        title_source = _without(said_first, subject_span, subject_extra)
    else:
        title_source = _without(remainder, span, extra_span)

    # Places are read from the whole sentence, not from the title source.
    #
    # "When I'm going back home, remind me to meet Rahul near Aminpur" puts
    # the journey clause *before* the instruction, and `remainder` begins
    # after "remind me" — so a reader of the remainder alone sees Aminpur and
    # never sees home. The spans are then taken from the title source
    # separately, because they are offsets into that string and the phrases
    # have to come out of the title: a card reading "meet my friend Rahul
    # near Aminpur when I'm going back home" is the sentence, not a title.
    places = places_said.read_places(raw)
    in_title = places_said.read_places(title_source)
    title = clean_title(_without(title_source, in_title.meeting_span, in_title.journey_span))

    if due_at is None and places.names_somewhere and title:
        # A place instead of a time, which is a complete request.
        #
        # This is the reported bug. Without this branch the sentence fell
        # through to "When should I remind you about …?" — asking for a clock
        # about a reminder whose whole point was a doorway, with the place it
        # named thrown away on the way past.
        return ReminderRequest(
            action="create",
            title=title,
            recurrence=recurrence,
            place_text=places.fires_at,
            heading_to=places.heading_to,
            reason="a place was named rather than a time",
            signals={
                "fires_at": places.fires_at,
                "heading_to": places.heading_to,
                "title_source": title_source.strip()[:120],
            },
        )

    if due_at is None and title and not partial_date and recurrence is None:
        # No time, no place, and nothing incomplete about it.
        #
        # "Call the bank" is a whole request. It used to come back as "When
        # should I remind you about \"Call the bank\"?" — which is the product
        # asking for a thing the person did not have and does not need to
        # supply, because an open task now starts asking by itself after a
        # delay they chose and then keeps asking until it is done.
        #
        # Exactly the same reasoning as the place branch above, and the same
        # reasoning the recorded path has always used: a request with no clock
        # in it is not an incomplete request. A typed task and a recorded one
        # should not follow different rules, and this is the one place they
        # did.
        #
        # Three things still make it a question rather than a task, and each
        # is narrower than "no time":
        #
        # * `partial_date` — "remind me tomorrow" named a *day*. An open task
        #   would start asking in an hour, today, which ignores the one piece
        #   of timing they did give. Asking which hour is answering them.
        # * `recurrence` — "every Tuesday" needs an hour to repeat at, and
        #   there is nothing to fall back on.
        # * no title — there is no task without a subject.
        return ReminderRequest(
            action="create_task",
            title=title,
            reason="no time and no place, which is a task rather than a reminder",
            signals={"title_source": title_source.strip()[:120]},
        )

    if due_at is None:
        if title:
            # Naming the thing back to them is the difference between a
            # question that reads as understanding and one that reads as
            # failure.
            question = (
                f'What time should I remind you about "{title}"?'
                if partial_date
                else f'When should I remind you about "{title}"?'
            )
        elif partial_date:
            question = "What should I remind you about, and at what time?"
        else:
            question = "What should I remind you about, and when?"
        return ReminderRequest(
            action="create",
            title=title,
            needs_clarification=True,
            question=question,
            reason="a date with no time" if partial_date else "no time was given",
            signals={"remainder": remainder[:120], "matched": label},
        )

    if not title:
        return ReminderRequest(
            action="create",
            due_at=due_at,
            recurrence=recurrence,
            needs_clarification=True,
            question="What should I remind you about?",
            reason="no subject was given",
        )

    if due_at > now + dt.timedelta(days=MAX_HORIZON_DAYS):
        return ReminderRequest(
            action="create",
            title=title,
            needs_clarification=True,
            question="That is a long way off. When should I remind you?",
            reason="beyond the horizon",
        )

    return ReminderRequest(
        action="create",
        title=title,
        due_at=due_at,
        recurrence=recurrence,
        # Carried even when a time was given. "Remind me at six near Aminpur"
        # states both, and dropping the place because a clock was also
        # present would lose half the request.
        place_text=places.fires_at,
        heading_to=places.heading_to,
        reason=f"matched {label}",
        signals={"matched": label, "title_source": title_source.strip()[:120]},
    )


# The schema handed to a model when one is configured. Kept beside the rules it
# replaces so the two cannot describe different shapes — the same arrangement
# ``core.intent`` uses for routing.
REMINDER_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "action": {
            "type": "string",
            "enum": [
                "create",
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
            ],
            "description": (
                "What the speaker asked for. Use 'create' when a time or a "
                "place was given, and 'create_task' when neither was — a "
                "sentence with no time and no place in it is a complete "
                "request for a task, not an incomplete request for a "
                "reminder. 'unknown' when it is not about reminders or "
                "tasks at all."
            ),
        },
        "date_without_time": {
            "type": "boolean",
            "description": (
                "True when a day was named but no hour was — 'tomorrow', "
                "'on Friday'. This is the one case that is genuinely "
                "incomplete: the person gave part of a time, so the missing "
                "hour is worth asking for. Leave it false when no day was "
                "named at all, which is a task rather than an unfinished "
                "reminder."
            ),
        },
        "title": {
            "type": "string",
            "description": (
                "What to be reminded about, in English, as a short imperative "
                "fragment: 'Call Abhilash', 'Pay the electricity bill'. Never "
                "include the time expression."
            ),
        },
        "due_at": {
            "type": ["string", "null"],
            "description": (
                "The first firing, ISO 8601 with an offset. Null when the speaker "
                "gave no time. Never invent one — a missing time must come back "
                "as null so the user can be asked."
            ),
        },
        "recurrence": {
            "type": ["object", "null"],
            "description": "The repeat rule, or null for a one-off.",
            "properties": {
                "freq": {"type": "string", "enum": ["daily", "weekly", "monthly"]},
                "interval": {"type": "integer", "minimum": 1},
                "by_weekday": {
                    "type": "array",
                    "items": {"type": "integer", "minimum": 0, "maximum": 6},
                    "description": "0 is Monday.",
                },
                "by_monthday": {"type": ["integer", "null"], "minimum": 1, "maximum": 31},
                "hour": {"type": "integer", "minimum": 0, "maximum": 23},
                "minute": {"type": "integer", "minimum": 0, "maximum": 59},
            },
            "required": ["freq"],
        },
        "match_query": {
            "type": "string",
            "description": (
                "For actions on an existing reminder: the words used to describe "
                "it, with 'my', 'the' and 'reminder' removed. Never an id."
            ),
        },
        "snooze_minutes": {"type": ["integer", "null"], "minimum": 1},
        "place_text": {
            "type": ["string", "null"],
            "description": (
                "WHERE to remind them, in the words they used — the place "
                "they will be when they want the reminder. 'near Aminpur' "
                "gives 'Aminpur'. Null when no place was named. Never the "
                "city or area the speaker is currently in: that is context "
                "for looking the name up, not the answer. Never a "
                "destination they said they were travelling to — that goes "
                "in heading_to."
            ),
        },
        "heading_to": {
            "type": ["string", "null"],
            "description": (
                "A destination the speaker said they would be travelling to, "
                "in their words: 'home', 'the office'. For 'when I'm going "
                "back home, remind me to meet Rahul near Aminpur' this is "
                "'home' and place_text is 'Aminpur' — the reminder belongs "
                "at Aminpur, and home only says when that is expected. Null "
                "when no journey was mentioned. When a journey is the ONLY "
                "place in the sentence ('remind me when I get home to take "
                "the tablets'), put the destination in place_text as well: "
                "arriving there is the moment."
            ),
        },
        "needs_clarification": {
            "type": "boolean",
            "description": (
                "True when the request cannot be acted on without asking. A "
                "place is an answer to 'when' — a request naming a place and "
                "no time is complete, not incomplete."
            ),
        },
        "question": {"type": "string", "description": "What to ask, when it cannot."},
    },
    "required": ["action", "title", "due_at", "needs_clarification"],
}

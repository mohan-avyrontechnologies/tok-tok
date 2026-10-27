"""Reminders.

    understand -> confirm -> store -> fire -> repeat

The same shape as voice routing, pointed at a clock instead of at a person,
and obeying the equivalent rule: **nothing is created or changed at a time the
user did not agree to.** Parsing never writes. Every action that targets an
existing reminder resolves a phrase to rows, and when more than one row
matches it stops and asks rather than picking.

Ownership is absolute. Every query is filtered by ``user_id``, and ``load``
answers "no such reminder" for somebody else's — not "forbidden", which would
confirm it exists.
"""

from __future__ import annotations

import datetime as dt
from typing import cast

from sqlalchemy import Select, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.config import Settings
from toktok.core import places_said
from toktok.core import reminders as rules
from toktok.core.errors import NotFoundError, ValidationError
from toktok.core.ids import new_id
from toktok.db.models import AuditLog, Obligation, Place, Reminder, User
from toktok.logging import get_logger
from toktok.modules.obligations.service import ObligationService
from toktok.modules.reminders import as_obligations, facade
from toktok.modules.reminders.schemas import (
    RecurrenceIn,
    RecurrenceOut,
    ReminderOut,
    ReminderPreview,
)
from toktok.providers.interfaces import LlmProvider

log = get_logger(__name__)

#: How close together two identical reminders have to be to count as one.
#:
#: See the note in `create`. Long enough to catch a double tap or a retried
#: request, short enough that setting the same reminder again on purpose still
#: works — which production shows people doing, minutes and days apart.
DOUBLE_SUBMIT_WINDOW = dt.timedelta(minutes=1)

# How far ahead "upcoming" reaches. Long enough to cover a planned week,
# short enough that a daily reminder does not bury everything else.
UPCOMING_DAYS = 30

# A single listing is a screen, not a data export.
MAX_LIST = 200

#: A row of this surface, in either table.
#:
#: Item 7, stage 4b. New reminders are written as obligations and the ones
#: already stored are still reminders, so every read here is a union and
#: every method that takes an id has to work on whichever it finds. The alias
#: exists so that is visible in the signatures rather than discovered.
#:
#: Temporary by design: once the data migration has run and stage 7 has
#: removed the old table, this becomes `Obligation` and the branches go.
Row = Reminder | Obligation


def is_legacy(row: Row) -> bool:
    """Whether this row is still in the `reminders` table."""
    return isinstance(row, Reminder)


# How close two matches have to be before a phrase is treated as ambiguous.
# Deliberately not a similarity threshold: any two rows whose titles both
# contain the phrase are ambiguous, full stop. Ranking them and taking the
# best would be exactly the silent guess the brief forbids.
MAX_MATCHES_SHOWN = 10


class ReminderService:
    def __init__(self, db: AsyncSession, settings: Settings, llm: LlmProvider) -> None:
        self.db = db
        self.settings = settings
        self.llm = llm

    @property
    def obligations(self) -> ObligationService:
        """The other half of the facade, on this session.

        A property rather than a constructor argument so that every caller
        of `ReminderService` — the router, the views, the assist engine —
        keeps working untouched. Cheap: it holds the session and nothing
        else.
        """
        return ObligationService(self.db)

    # -- the user's zone --------------------------------------------------
    async def zone_for(self, user_id: str, override: str | None = None) -> str:
        """The zone to read times in: what the client sent, else the account's.

        The client's own zone wins because it is the more current fact — a
        person travelling has their phone's clock right and their profile
        stale — but it is only ever used for *interpreting* this request. It
        does not overwrite the account.
        """
        if override:
            return override
        stored = await self.db.scalar(select(User.timezone).where(User.id == user_id))
        return stored or rules.DEFAULT_TIMEZONE

    # -- understanding ----------------------------------------------------
    async def understand(
        self, *, user_id: str, text: str, timezone: str | None, now: dt.datetime | None = None
    ) -> rules.ReminderRequest:
        """Ask the model, or fall back to the rules.

        The model's output is validated into the same dataclass the rules
        produce, so nothing downstream knows or cares which one ran — the
        arrangement ``VoiceRoutingService._extract`` uses for routing.
        """
        zone = await self.zone_for(user_id, timezone)
        moment = now or dt.datetime.now(dt.UTC)

        if self.llm.name == "stub":
            return rules.parse(text, now=moment, timezone=zone)

        result = await self.llm.extract(
            system=(
                "You turn a spoken or typed sentence into a reminder or a "
                "task. Work out what the person wants to be reminded about, "
                "and when or where. "
                "Never invent a time that was not stated — if there is no time, "
                "set due_at to null. A sentence that names a PLACE instead of a "
                "time is complete, not incomplete: fill place_text and leave "
                "needs_clarification false. "
                # The sentence this whole report was about. The old prompt
                # said the opposite — "only set it true when the sentence
                # gives neither a time nor a place" — so "Call the bank"
                # came back as a question in the model's own words.
                "A sentence with NEITHER a time nor a place is also complete: "
                "it is a task. Use action 'create_task', leave due_at null "
                "and leave needs_clarification false. A task reminds the "
                "person by itself after a delay they have chosen, so there "
                "is nothing to ask them for. "
                "The one genuinely incomplete case is a day with no hour — "
                "'remind me tomorrow'. Set date_without_time true for that, "
                "keep action 'create', and set needs_clarification true. "
                "The title must be English and "
                "must not contain the time expression or the place. "
                # The distinction the whole feature turns on, stated here as
                # well as in the field descriptions, because this is the
                # sentence the model reads first.
                "Keep three kinds of place apart. Where to remind them goes in "
                "place_text. A destination they are travelling to goes in "
                "heading_to. The city or area they are currently in is context "
                "for looking a name up and is never either of those — do not "
                "put it in any field. "
                f"The speaker's timezone is {zone}; the current time is "
                f"{moment.isoformat()}."
            ),
            prompt=text,
            schema=rules.REMINDER_SCHEMA,
        )
        parsed = self._from_model(result.data, zone=zone, moment=moment)
        if parsed is None:
            # A malformed result is an error, not something to salvage —
            # falling back to the rules is safer than half-trusting it.
            log.warning("reminders.model_output_rejected", model=result.model)
            return rules.parse(text, now=moment, timezone=zone)
        return parsed

    @staticmethod
    def _from_model(
        data: dict[str, object], *, zone: str, moment: dt.datetime
    ) -> rules.ReminderRequest | None:
        """Validate a model's answer into the rules' own shape, or reject it."""
        action = data.get("action")
        if action not in (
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
        ):
            return None

        due_at: dt.datetime | None = None
        raw_due = data.get("due_at")
        if isinstance(raw_due, str) and raw_due:
            try:
                parsed = dt.datetime.fromisoformat(raw_due)
            except ValueError:
                return None
            # A model that answers without an offset means local time. Reading
            # it as UTC would fire a 9 AM reminder in the middle of the night.
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=rules.resolve_zone(zone))
            due_at = parsed.astimezone(dt.UTC)

        recurrence: rules.Recurrence | None = None
        raw_rule = data.get("recurrence")
        if isinstance(raw_rule, dict) and raw_rule.get("freq") in ("daily", "weekly", "monthly"):
            weekdays = raw_rule.get("by_weekday")
            recurrence = rules.Recurrence(
                freq=raw_rule["freq"],
                interval=max(1, int(raw_rule.get("interval") or 1)),
                by_weekday=tuple(int(d) for d in weekdays if isinstance(d, int) and 0 <= d <= 6)
                if isinstance(weekdays, list)
                else (),
                by_monthday=int(raw_rule["by_monthday"])
                if isinstance(raw_rule.get("by_monthday"), int)
                else None,
                hour=int(raw_rule.get("hour") or rules.DEFAULT_RECURRING_HOUR),
                minute=int(raw_rule.get("minute") or 0),
            )
            if due_at is None:
                due_at = rules.next_occurrence(
                    recurrence, after=moment, zone=rules.resolve_zone(zone)
                )

        # A place the model read, in the words that were said.
        #
        # Validated to a string here rather than trusted, like everything
        # else out of the model, and capped at the column's width.
        raw_place = data.get("place_text")
        place_text = str(raw_place).strip()[: rules.MAX_TITLE_LENGTH] if raw_place else ""
        raw_heading = data.get("heading_to")
        heading_to = str(raw_heading).strip()[: rules.MAX_TITLE_LENGTH] if raw_heading else ""
        # A journey that is the only place named fires at its destination —
        # "remind me when I get home" means arriving home. The schema asks
        # the model to do this itself; applied here too, because a prompt is
        # a request and this is the one case where getting it wrong produces
        # a reminder with nowhere to fire.
        if not place_text and heading_to:
            place_text = heading_to

        # A request with no time is not an incomplete request, and this is
        # the line that used to insist otherwise.
        #
        # It forced `needs_clarification` true for any `create` with no time
        # and no place, overriding whatever the model said — so "Call the
        # bank" came back as a question however the prompt was worded. The
        # rules parser had already been taught that such a sentence is a
        # task; this is the model path, which is the one that actually runs
        # in production, and it had not.
        #
        # Normalised here rather than left to the prompt, deliberately. A
        # prompt is a request: the model will sometimes answer `create` with
        # a null time because that is what it was told last month, and the
        # consequence of believing it is silence — the exact failure this
        # feature exists to remove. So the rule is applied to the answer.
        #
        # `date_without_time` is the one case that stays a question. A day
        # with no hour is part of a time, so the missing half is worth
        # asking for — and a task would start asking today, which ignores
        # the one piece of timing they did give.
        partial_date = bool(data.get("date_without_time"))
        if action == "create" and due_at is None and not place_text and not partial_date:
            action = "create_task"

        needs = bool(data.get("needs_clarification")) and action != "create_task"
        if action == "create" and due_at is None and not place_text and partial_date:
            # Belt and braces the other way: a day with no hour has to ask,
            # whether or not the model remembered to say so.
            needs = True
        snooze_raw = data.get("snooze_minutes")

        return rules.ReminderRequest(
            action=action,
            title=str(data.get("title") or "").strip()[: rules.MAX_TITLE_LENGTH],
            due_at=due_at,
            recurrence=recurrence,
            match_query=str(data.get("match_query") or "").strip(),
            place_text=place_text,
            heading_to=heading_to,
            snooze_minutes=int(snooze_raw) if isinstance(snooze_raw, int) else None,
            needs_clarification=needs,
            question=str(data.get("question") or "") or "When should I remind you?",
            reason="extracted by model",
        )

    async def preview(
        self,
        *,
        user_id: str,
        text: str,
        timezone: str | None,
        now: dt.datetime | None = None,
    ) -> ReminderPreview:
        """Understand a request and show what would happen. Writes nothing."""
        zone = await self.zone_for(user_id, timezone)
        request = await self.understand(user_id=user_id, text=text, timezone=zone, now=now)

        matches: list[Row] = []
        ambiguous = False
        if request.action in ("cancel", "reschedule", "snooze", "complete", "pause", "resume"):
            matches = await self.find_matching(user_id=user_id, query=request.match_query)
            ambiguous = len(matches) > 1

        # Whether a named destination is somewhere this person has saved.
        #
        # Only asked about the words that mean a saved place — "home", "the
        # office". A locality name is a geocoding question and is answered by
        # the client's one-time confirmation; "home" is not, and a geocoder
        # asked for it returns a town in Michigan. So when somebody says
        # "when I'm going back home" and has never saved a home, the honest
        # answer is to say so and let them be asked.
        destination_known = True
        wanted = places_said.points_at_a_saved_place(request.heading_to)
        if wanted is not None:
            destination_known = (
                await self.db.scalar(
                    select(Place.id).where(Place.user_id == user_id, Place.kind == wanted).limit(1)
                )
                is not None
            )

        return ReminderPreview(
            action=request.action,
            title=request.title,
            due_at=request.due_at,
            due_label=self.describe_due(request.due_at, zone) if request.due_at else "",
            recurrence=self._recurrence_out(request.recurrence),
            timezone=zone,
            needs_clarification=request.needs_clarification,
            question=request.question,
            matches=[self.to_out(r) for r in matches[:MAX_MATCHES_SHOWN]],
            ambiguous=ambiguous,
            place_text=request.place_text,
            heading_to=request.heading_to,
            destination_known=destination_known,
            snooze_minutes=request.snooze_minutes,
            reason=request.reason,
        )

    # -- matching ---------------------------------------------------------
    async def find_matching(self, *, user_id: str, query: str) -> list[Row]:
        """Reminders whose title contains the phrase the user used.

        Substring, case-insensitive, and **every** hit is returned — the
        caller decides what to do when there is more than one. Returning a
        ranked best guess would make "cancel my bill reminder" silently
        cancel one of two bills, which is the failure this feature cannot
        afford.

        An empty query returns nothing rather than everything: "snooze this
        reminder" carries no phrase, and the client sends the id it is
        already showing instead.
        """
        cleaned = (query or "").strip()
        if not cleaned:
            return []

        rows = await self.db.scalars(
            self._owned(user_id)
            .where(
                Reminder.status.in_(("pending", "paused")),
                Reminder.title.ilike(f"%{cleaned}%"),
            )
            .order_by(Reminder.due_at.asc())
            .limit(MAX_MATCHES_SHOWN + 1)
        )
        # And the new table, or "cancel my six o'clock reminder" silently
        # stops working for anything created from today onward.
        theirs = await facade.matching(
            self.obligations, user_id=user_id, text=cleaned, limit=MAX_MATCHES_SHOWN + 1
        )
        found: list[Row] = [*rows, *theirs]
        found.sort(key=self.due_of)
        return found[: MAX_MATCHES_SHOWN + 1]

    @staticmethod
    def _owned(user_id: str) -> Select[tuple[Reminder]]:
        """Every read starts here. There is no query in this module that does
        not filter by owner, and routing them all through one helper is what
        makes that checkable rather than a habit.

        It is now also what makes soft delete checkable. A deleted reminder is
        excluded once, here, rather than in each of the callers — which is the
        difference between a rule and a habit, and this module already made
        that choice once for ownership."""
        return select(Reminder).where(
            Reminder.user_id == user_id,
            Reminder.deleted_at.is_(None),
            # And it must not already have moved.
            #
            # The data migration copies a reminder into `obligations` keeping
            # its id, and leaves the original row in place so that rolling
            # back is dropping an insert rather than restoring a delete. For
            # the window between that migration and stage 7, then, both
            # tables hold the same reminder — and a union that read both
            # returned every migrated row twice, under one id, with two
            # different sets of actions wired to it.
            #
            # Caught by the migration's own tests, which is what they are
            # for. Excluded here rather than de-duplicated after the fact,
            # because this is the one place every read of the old table goes
            # through, and because a row dropped by a cap in one half and
            # not the other would slip past a de-duplication.
            ~select(Obligation.id).where(Obligation.id == Reminder.id).exists(),
        )

    # -- reading ----------------------------------------------------------
    async def load(self, reminder_id: str, user_id: str) -> Row:
        """The row with this id, from whichever table holds it.

        One place decides which storage an id belongs to, and every method
        that acts on an id goes through here. Deciding twice is how the two
        halves would come to disagree about who owns a row.

        The new table is asked first: everything created from now on is
        there, so the common case is one query.
        """
        obligation = await self.db.scalar(facade.owned(user_id).where(Obligation.id == reminder_id))
        if obligation is not None:
            return obligation
        reminder = await self.db.scalar(self._owned(user_id).where(Reminder.id == reminder_id))
        if reminder is None:
            # Same answer whether it never existed or belongs to someone else.
            # "Forbidden" would confirm that a reminder with this id exists,
            # which is itself a leak.
            raise NotFoundError("That reminder no longer exists.")
        return reminder

    # -- the parts of a row this surface reads, whichever table it is in ---
    @staticmethod
    def due_of(row: Row) -> dt.datetime:
        return row.due_at if isinstance(row, Reminder) else as_obligations.due_at_of(row)

    @staticmethod
    def title_of(row: Row) -> str:
        return row.title if isinstance(row, Reminder) else row.task

    @staticmethod
    def status_of(row: Row) -> str:
        return row.status if isinstance(row, Reminder) else as_obligations.status_of(row)

    @staticmethod
    def zone_of(row: Row) -> str:
        return row.timezone

    async def list_for(
        self,
        *,
        user_id: str,
        status: str | None = None,
        include_done: bool = False,
    ) -> list[Row]:
        """Everything of this person's, from both tables, soonest first.

        Sorted after the union rather than in SQL. A single `UNION` would
        need both halves to project the same columns, which they do not —
        `title` against `task`, `due_at` against `deadline_at` — and faking
        that in the query would put the translation in two places. The cap
        is a screenful either way.
        """
        query = self._owned(user_id)
        if status:
            query = query.where(Reminder.status == status)
        elif not include_done:
            query = query.where(Reminder.status.in_(("pending", "paused")))
        legacy = await self.db.scalars(query.order_by(Reminder.due_at.asc()).limit(MAX_LIST))

        theirs = await self.db.scalars(
            facade.listed(user_id, include_done=include_done or bool(status)).limit(MAX_LIST)
        )
        rows: list[Row] = [*legacy, *theirs]
        if status:
            # Filtered here because the four statuses are derived for an
            # obligation rather than stored, so there is no column to compare
            # against. Only `list_for(status=...)` reaches this, and nothing
            # in the product asks for more than one status at a time.
            rows = [row for row in rows if self.status_of(row) == status]
        rows.sort(key=self.due_of)
        return rows[:MAX_LIST]

    async def legacy_only(self, *, user_id: str, include_done: bool = False) -> list[Reminder]:
        """The rows still in the `reminders` table, and nothing else.

        For the merged views, which show obligations through their own path:
        a reminder-backed obligation returned here as well would appear twice
        on one screen under two different names. Stage 7 deletes this along
        with the table.
        """
        query = self._owned(user_id)
        if not include_done:
            query = query.where(Reminder.status.in_(("pending", "paused")))
        rows = await self.db.scalars(query.order_by(Reminder.due_at.asc()).limit(MAX_LIST))
        return list(rows)

    async def split_buckets(
        self, *, user_id: str, timezone: str | None = None
    ) -> tuple[list[Row], list[Row], list[Row], list[Row]]:
        """Everything live, and the same rows split by when they are due.

        "Today" is the user's calendar day in their own zone, not a rolling
        24 hours — someone asking at 11 PM means "the rest of today", and a
        24-hour window would hand them tomorrow evening as well.

        **Overdue is its own bucket**, and that is the point of this function
        having changed. A one-off stays ``pending`` after it fires, on purpose,
        so it can still be snoozed or completed once it rings. But "today" had
        no lower bound, so a reminder that fired three weeks ago and was never
        acknowledged sat in Today for ever — every day, indistinguishable from
        something genuinely due this afternoon. Given long enough, Today fills
        with things that already happened and stops meaning anything.

        Nothing is hidden and nothing is auto-completed to make the list tidy.
        Marking an unacknowledged reminder `completed` would record that the
        person dealt with it, which is a claim the server cannot make. Saying
        "this one is from before today" is a fact, and it is enough.
        """
        zone_name = await self.zone_for(user_id, timezone)
        zone = rules.resolve_zone(zone_name)
        now = dt.datetime.now(dt.UTC)
        local_today = now.astimezone(zone).date()
        start_of_today = rules.to_utc(dt.datetime.combine(local_today, dt.time(0, 0)), zone)
        end_of_today = rules.to_utc(
            dt.datetime.combine(local_today + dt.timedelta(days=1), dt.time(0, 0)), zone
        )
        horizon = now + dt.timedelta(days=UPCOMING_DAYS)

        live = await self.list_for(user_id=user_id)
        # `due_of` rather than the column: half of these rows are obligations
        # now, where the same instant is `deadline_at`.
        overdue = [r for r in live if self.due_of(r) < start_of_today]
        today = [r for r in live if start_of_today <= self.due_of(r) < end_of_today]
        upcoming = [r for r in live if end_of_today <= self.due_of(r) <= horizon]
        return live, overdue, today, upcoming

    # -- writing ----------------------------------------------------------
    async def create(
        self,
        *,
        user_id: str,
        title: str,
        due_at: dt.datetime,
        timezone: str | None,
        recurrence: RecurrenceIn | None,
        # Not `type`: the column and the wire field are both `type`, matching
        # `Message.type` and `Conversation.type`, but a parameter by that name
        # shadows the builtin inside this function.
        reminder_type: str = "personal",
        # The message this came out of, when a chat created it rather than a
        # person asking. Both halves of a promise carry the same id, which
        # is what makes them one commitment rather than two loose rows.
        source_message_id: str | None = None,
        source: str = "text",
        source_transcript: str | None = None,
        language: str | None = None,
        # A place reminder, once the person has said which place they meant.
        # Both or neither: see `CreateReminderRequest`.
        place_id: str | None = None,
        trigger: str | None = None,
        # What was said about a journey, kept as words beside the task.
        heading_to: str | None = None,
    ) -> Row:
        """A new reminder, stored as an obligation.

        Every validation above the storage is unchanged and runs first: the
        past-time refusal, the horizon, the recomputation of a repeating
        reminder's first instant from its own rule, and the one-minute
        double-submit window. Those are the rules of this surface and they
        do not care which table the row lands in.

        One exception, and it is deliberate. A reminder carrying a
        `source_message_id` comes from the old assist engine reading a chat
        message, and keeps going to the old table. Those rows are already
        excluded from the merged views — they are the same commitments the
        obligation engine records, and showing both would show one promise
        twice — so moving them now would mean deciding what to do about that
        duplication in the middle of a storage change. Stage 7 retires that
        engine and this branch with it.
        """
        cleaned = (title or "").strip()
        if not cleaned:
            raise ValidationError("A reminder needs something to say.")

        zone_name = await self.zone_for(user_id, timezone)
        moment = dt.datetime.now(dt.UTC)
        when = due_at.astimezone(dt.UTC)

        # A place reminder needs both halves, and a place this person owns.
        #
        # Refused rather than coerced, which is the rule this product follows
        # for every trigger: a trigger with no place can never fire, and
        # answering "saved" to something that will never happen is the one
        # failure mode a reminder cannot have. `trigger_from_client` makes
        # the same argument at the obligation router.
        if (place_id is None) != (trigger is None):
            raise ValidationError("A place reminder needs both a place and a trigger.")
        if place_id is not None:
            owns = await self.db.scalar(
                select(Place.id).where(Place.id == place_id, Place.user_id == user_id)
            )
            if owns is None:
                # The same answer as for a place that never existed. Saying
                # "not yours" would confirm that a place with this id exists.
                raise NotFoundError("That place no longer exists.")

        # The horizon and the past-time refusal are about a clock, and a
        # place reminder has none: it carries a far-future instant it will
        # never reach, exactly as the reminders table did for its own place
        # reminders. Checking it against "already passed" would refuse the
        # reminder, and against the horizon would refuse it too.
        if place_id is None and recurrence is None and when <= moment:
            # A one-off in the past would be swept up and fired the instant it
            # is written, which reads as a bug however it got there.
            raise ValidationError("That time has already passed. Pick a time in the future.")

        if place_id is None and when > moment + dt.timedelta(days=rules.MAX_HORIZON_DAYS):
            raise ValidationError("That is too far ahead to set a reminder for.")

        if recurrence is not None:
            # Recompute from the rule rather than trusting the instant the
            # client sent: the two must agree, and the rule is the one that
            # governs every firing after the first.
            when = rules.next_occurrence(
                self._to_rule(recurrence),
                after=moment,
                zone=rules.resolve_zone(zone_name),
                inclusive=True,
            )

        # A second identical reminder seconds after the first is a double
        # submit, not a second reminder.
        #
        # Found in production: "I have a call with Manoj" twice, created 2.3
        # seconds apart, with `due_at` differing by 3.6 seconds because each
        # computed "in twelve minutes" from its own arrival. The person set
        # one reminder and got two, and nothing on the way in noticed.
        #
        # Bounded in time, and that bound is the whole design. The same
        # production query found "Call Manoj" twice five minutes apart and
        # "Meeting with Uday" three times over three days — those are
        # decisions, not accidents, and a dedupe that swallowed them would be
        # a product that refuses to let somebody set the same reminder twice.
        # A minute is comfortably longer than a retry or a double tap and
        # comfortably shorter than changing your mind.
        #
        # Matched on the title and the window rather than on `due_at`, because
        # the duplicates had *different* due times — computed relative to
        # their own creation — so comparing the instants would have missed
        # exactly the case this exists for.
        existing: Row | None = await facade.recent_duplicate(
            self.obligations,
            user_id=user_id,
            title=cleaned[: rules.MAX_TITLE_LENGTH],
            window=DOUBLE_SUBMIT_WINDOW,
            now=moment,
        )
        if existing is None:
            existing = await self.db.scalar(
                select(Reminder)
                .where(
                    Reminder.user_id == user_id,
                    Reminder.title == cleaned[: rules.MAX_TITLE_LENGTH],
                    Reminder.status == "pending",
                    Reminder.deleted_at.is_(None),
                    Reminder.created_at >= moment - DOUBLE_SUBMIT_WINDOW,
                )
                .order_by(Reminder.created_at.desc())
                .limit(1)
            )
        if existing is not None:
            # The first one, returned as though it had just been created.
            # Deliberately not an error: from the caller's side the request
            # succeeded both times, and the second answer being "here is the
            # reminder you asked for" is true.
            log.info(
                "reminders.duplicate_ignored",
                reminder_id=existing.id,
                source=source,
                seconds_since=int((moment - existing.created_at).total_seconds()),
            )
            return existing

        if source_message_id is None:
            return await facade.create(
                self.obligations,
                user_id=user_id,
                title=cleaned[: rules.MAX_TITLE_LENGTH],
                due_at=when,
                timezone=zone_name,
                recurrence=self._to_rule(recurrence) if recurrence else None,
                reminder_type=reminder_type,
                source=source,
                source_transcript=source_transcript,
                language=language,
                place_id=place_id,
                trigger=trigger,
                heading_to=heading_to,
                now=moment,
            )

        reminder = Reminder(
            id=new_id(),
            user_id=user_id,
            title=cleaned[: rules.MAX_TITLE_LENGTH],
            due_at=when,
            timezone=zone_name,
            status="pending",
            type=reminder_type,
            source_message_id=source_message_id,
            freq=recurrence.freq if recurrence else None,
            interval=recurrence.interval if recurrence else 1,
            by_weekday=list(recurrence.by_weekday) if recurrence else [],
            by_monthday=recurrence.by_monthday if recurrence else None,
            at_hour=recurrence.hour
            if recurrence
            else when.astimezone(rules.resolve_zone(zone_name)).hour,
            at_minute=recurrence.minute
            if recurrence
            else when.astimezone(rules.resolve_zone(zone_name)).minute,
            source=source,
            source_transcript=source_transcript,
            language=language,
        )
        self.db.add(reminder)
        await self.db.flush()

        log.info(
            "reminders.created",
            reminder_id=reminder.id,
            recurring=bool(reminder.freq),
            source=source,
            due_in_seconds=int((when - moment).total_seconds()),
        )
        return reminder

    async def update(
        self,
        *,
        reminder_id: str,
        user_id: str,
        title: str | None = None,
        due_at: dt.datetime | None = None,
        timezone: str | None = None,
        recurrence: RecurrenceIn | None = None,
        clear_recurrence: bool = False,
    ) -> Row:
        row = await self.load(reminder_id, user_id)
        if isinstance(row, Obligation):
            return await facade.update(
                self.obligations,
                row,
                user_id=user_id,
                title=title,
                due_at=due_at,
                timezone=timezone,
                recurrence=recurrence,
                clear_recurrence=clear_recurrence,
                now=dt.datetime.now(dt.UTC),
            )

        reminder = row
        if reminder.status == "cancelled":
            raise ValidationError("That reminder was cancelled. Create a new one.")

        if title is not None:
            cleaned = title.strip()
            if not cleaned:
                raise ValidationError("A reminder needs something to say.")
            reminder.title = cleaned[: rules.MAX_TITLE_LENGTH]

        if timezone:
            reminder.timezone = timezone

        if clear_recurrence:
            reminder.freq = None
            reminder.by_weekday = []
            reminder.by_monthday = None
            reminder.interval = 1
        elif recurrence is not None:
            reminder.freq = recurrence.freq
            reminder.interval = recurrence.interval
            reminder.by_weekday = list(recurrence.by_weekday)
            reminder.by_monthday = recurrence.by_monthday
            reminder.at_hour = recurrence.hour
            reminder.at_minute = recurrence.minute
            reminder.due_at = rules.next_occurrence(
                self._to_rule(recurrence),
                after=dt.datetime.now(dt.UTC),
                zone=rules.resolve_zone(reminder.timezone),
                inclusive=True,
            )

        if due_at is not None:
            when = due_at.astimezone(dt.UTC)
            if when <= dt.datetime.now(dt.UTC):
                raise ValidationError("That time has already passed. Pick a time in the future.")
            reminder.due_at = when
            # Editing the time of a repeating reminder moves the rule with it,
            # otherwise the change lasts exactly one cycle and then silently
            # reverts — which users report as "it went back on its own".
            local = when.astimezone(rules.resolve_zone(reminder.timezone))
            reminder.at_hour = local.hour
            reminder.at_minute = local.minute
            # An explicit new time supersedes a snooze.
            reminder.snoozed_from = None

        # Editing a reminder that had been completed or paused brings it back:
        # the user is plainly still interested in it.
        if reminder.status in ("completed", "paused") and (due_at or recurrence):
            reminder.status = "pending"
            reminder.completed_at = None

        await self.db.flush()
        log.info("reminders.updated", reminder_id=reminder.id)
        return reminder

    async def snooze(self, *, reminder_id: str, user_id: str, minutes: int) -> Row:
        row = await self.load(reminder_id, user_id)
        if isinstance(row, Obligation):
            return await facade.snooze(
                self.obligations,
                row,
                user_id=user_id,
                minutes=minutes,
                now=dt.datetime.now(dt.UTC),
            )

        reminder = row
        if reminder.status == "cancelled":
            raise ValidationError("That reminder was cancelled.")

        # From now, not from the original time. Snoozing a reminder that fired
        # forty minutes ago by ten minutes has to mean ten minutes from now,
        # or it fires again immediately.
        now = dt.datetime.now(dt.UTC)
        if reminder.snoozed_from is None:
            reminder.snoozed_from = reminder.due_at
        reminder.due_at = now + dt.timedelta(minutes=minutes)
        reminder.status = "pending"
        await self.db.flush()

        log.info("reminders.snoozed", reminder_id=reminder.id, minutes=minutes)
        return reminder

    async def complete(self, *, reminder_id: str, user_id: str) -> Row:
        """Mark as done — and for a repeat, move to the next occurrence.

        Completing one instance of "every Monday" does not end the series.
        Treating it as the end is the single most common way a recurring
        reminder disappears without the user asking it to.
        """
        row = await self.load(reminder_id, user_id)
        if isinstance(row, Obligation):
            return await facade.complete(self.obligations, row, user_id=user_id)

        reminder = row
        now = dt.datetime.now(dt.UTC)

        if reminder.freq:
            # Past the occurrence being completed, not merely past now.
            # Someone ticking off Monday's standup on Sunday evening means
            # "this one is dealt with" — advancing from `now` would land on
            # the very same Monday and the tick would appear to do nothing.
            # For one already overdue, `now` is the later of the two and
            # skips the instances that were missed.
            reminder.due_at = self.next_after(reminder, after=max(now, reminder.due_at))
            reminder.snoozed_from = None
            reminder.status = "pending"
            log.info("reminders.instance_completed", reminder_id=reminder.id)
        else:
            reminder.status = "completed"
            reminder.completed_at = now
            log.info("reminders.completed", reminder_id=reminder.id)

        await self.db.flush()
        return reminder

    async def delete(self, *, reminder_id: str, user_id: str) -> Row:
        """Take it off the list for good, without losing the row.

        Different from `cancel`, which is a status and stays visible under
        Done — somebody who cancelled a reminder usually still wants to see
        that they did. Deleting is the other thing: make it go away.

        Idempotent. Deleting twice is one answer arriving twice, which happens
        with a double tap and is not an error.

        The one read in this module that deliberately does not go through
        `_owned`, because `_owned` excludes deleted rows and this is the one
        operation whose subject may already be one. Routed through it, the
        guard below was unreachable and the second tap got a 404 — an error on
        the card for an operation that had in fact succeeded. Ownership is
        still checked, which is the part `_owned` exists for.
        """
        # The new table first, like `load`: a migrated reminder is in both,
        # and soft-deleting the old row would leave the live one behind —
        # the reminder would vanish from the list and go off anyway.
        moved = await self.db.scalar(facade.owned(user_id).where(Obligation.id == reminder_id))
        if moved is not None:
            return await facade.delete(self.obligations, obligation_id=reminder_id, user_id=user_id)

        reminder = await self.db.scalar(
            select(Reminder).where(Reminder.id == reminder_id, Reminder.user_id == user_id)
        )
        if reminder is None:
            # Not in the old table, so either in the new one or gone. The
            # same idempotence applies there and for the same reason.
            return await facade.delete(self.obligations, obligation_id=reminder_id, user_id=user_id)
        if reminder.deleted_at is None:
            reminder.deleted_at = dt.datetime.now(dt.UTC)
            await self.db.flush()
            log.info("reminders.deleted", reminder_id=reminder.id, was=reminder.status)
        return reminder

    async def delete_finished(self, *, user_id: str, since: dt.datetime) -> int:
        """Delete everything of this person's that is already over.

        `since` is the window the Done view is showing. Clearing rows older
        than that would delete things somebody cannot see, which is the one
        way a "clear what is on screen" button can be alarming.

        Returns how many went, so the screen can say so.
        """
        rows = await self.db.scalars(
            self._owned(user_id).where(Reminder.status.in_(("completed", "cancelled")))
        )
        now = dt.datetime.now(dt.UTC)
        count = 0
        for reminder in rows:
            ended = reminder.completed_at or reminder.due_at
            if ended is None or ended < since:
                continue
            reminder.deleted_at = now
            count += 1
        await self.db.flush()
        log.info("reminders.cleared_done", count=count)
        return count + await facade.delete_finished(
            self.obligations, user_id=user_id, since=since, now=now
        )

    async def cancel(self, *, reminder_id: str, user_id: str) -> Row:
        row = await self.load(reminder_id, user_id)
        if isinstance(row, Obligation):
            return await facade.cancel(self.obligations, row, user_id=user_id)

        reminder = row
        reminder.status = "cancelled"
        await self.db.flush()
        log.info("reminders.cancelled", reminder_id=reminder.id)
        return reminder

    async def set_paused(self, *, reminder_id: str, user_id: str, paused: bool) -> Row:
        """Hold a repeating reminder without losing it."""
        row = await self.load(reminder_id, user_id)
        if isinstance(row, Obligation):
            # The same refusals, enforced there: only a repeat can be held,
            # and not one that is already finished.
            return await self.obligations.set_paused(
                user_id=user_id, obligation_id=row.id, paused=paused
            )

        reminder = row
        if not reminder.freq:
            raise ValidationError("Only a repeating reminder can be paused.")
        if reminder.status == "cancelled":
            raise ValidationError("That reminder was cancelled.")

        if paused:
            reminder.status = "paused"
        else:
            reminder.status = "pending"
            # Resuming after the rule has moved on: catch up to the next real
            # occurrence rather than firing for every one that was missed
            # while it was held.
            reminder.due_at = self.next_after(reminder, after=dt.datetime.now(dt.UTC))
        await self.db.flush()
        log.info("reminders.paused" if paused else "reminders.resumed", reminder_id=reminder.id)
        return reminder

    # -- recurrence -------------------------------------------------------
    @staticmethod
    def _to_rule(recurrence: RecurrenceIn) -> rules.Recurrence:
        return rules.Recurrence(
            freq=recurrence.freq,
            interval=recurrence.interval,
            by_weekday=tuple(recurrence.by_weekday),
            by_monthday=recurrence.by_monthday,
            hour=recurrence.hour,
            minute=recurrence.minute,
        )

    @staticmethod
    def rule_of(reminder: Reminder) -> rules.Recurrence | None:
        # Checked against the literals rather than for truthiness: the column
        # is a plain string, and a row carrying a freq the code no longer
        # understands should read as "not repeating" instead of being handed
        # to the occurrence walker, which would not know what to do with it.
        # The check constraint makes that unlikely; a rolled-back migration
        # makes it possible.
        freq = reminder.freq
        if freq not in ("daily", "weekly", "monthly"):
            return None
        return rules.Recurrence(
            # The cast carries no risk: the line above is the runtime check
            # that makes it true. The column is a plain string, so the type
            # checker cannot see the narrowing on its own.
            freq=cast(rules.Frequency, freq),
            interval=reminder.interval,
            by_weekday=tuple(reminder.by_weekday or ()),
            by_monthday=reminder.by_monthday,
            hour=reminder.at_hour,
            minute=reminder.at_minute,
        )

    @classmethod
    def next_after(cls, reminder: Reminder, *, after: dt.datetime) -> dt.datetime:
        """When this repeating reminder fires next, following ``after``.

        Public because the worker needs it too: firing a reminder and
        advancing it are the same operation seen from two sides, and having
        the sweep reimplement the walk is how the two would drift.
        """
        rule = cls.rule_of(reminder)
        if rule is None:
            return reminder.due_at
        return rules.next_occurrence(rule, after=after, zone=rules.resolve_zone(reminder.timezone))

    # -- presenting -------------------------------------------------------
    @staticmethod
    def describe_due(when: dt.datetime, timezone: str) -> str:
        """ "Tomorrow · 10:00 AM". English, rendered once, server-side.

        Two clients turning a UTC instant plus a zone into a day name is two
        chances to disagree about which day it is, and this string is the
        thing the user checks before agreeing to the reminder.
        """
        zone = rules.resolve_zone(timezone)
        local = when.astimezone(zone)
        today = dt.datetime.now(dt.UTC).astimezone(zone).date()
        delta = (local.date() - today).days

        if delta == 0:
            day = "Today"
        elif delta == 1:
            day = "Tomorrow"
        elif delta == -1:
            day = "Yesterday"
        elif 1 < delta < 7:
            day = local.strftime("%A")
        elif local.year == today.year:
            day = local.strftime("%a %d %b")
        else:
            day = local.strftime("%a %d %b %Y")

        return f"{day} · {rules.format_clock(local.hour, local.minute)}"

    @staticmethod
    def _recurrence_out(rule: rules.Recurrence | None) -> RecurrenceOut | None:
        if rule is None:
            return None
        return RecurrenceOut(
            freq=rule.freq,
            interval=rule.interval,
            by_weekday=list(rule.by_weekday),
            by_monthday=rule.by_monthday,
            hour=rule.hour,
            minute=rule.minute,
            label=rule.describe(),
        )

    def to_out(self, reminder: Row) -> ReminderOut:
        """One row, as a reminder, from either table.

        The label is rendered here for both, so "Tomorrow · 10:00 AM" cannot
        come out differently depending on where the row happens to live.
        """
        if isinstance(reminder, Obligation):
            return facade.to_out(
                reminder,
                due_label=self.describe_due(as_obligations.due_at_of(reminder), reminder.timezone),
            )
        return ReminderOut(
            id=reminder.id,
            title=reminder.title,
            due_at=reminder.due_at,
            timezone=reminder.timezone,
            status=reminder.status,
            type=reminder.type,
            recurrence=self._recurrence_out(self.rule_of(reminder)),
            due_label=self.describe_due(reminder.due_at, reminder.timezone),
            snoozed=reminder.snoozed_from is not None,
            last_fired_at=reminder.last_fired_at,
            fire_count=reminder.fire_count,
            completed_at=reminder.completed_at,
            source=reminder.source,
            language=reminder.language,
            created_at=reminder.created_at,
        )

    # -- the record -------------------------------------------------------
    async def record(self, *, reminder: Row, action: str, **meta: object) -> None:
        """Append what happened, using the audit log the rest of the app uses.

        Reminders fire on their own, hours after anyone asked for them. When
        somebody says "it never went off", this is the only thing that can
        answer.
        """
        # Written for both storages, with the same action names. "It never
        # went off" is answered from this log, and an answer that only
        # covers rows created before a particular Thursday is not one.
        self.db.add(
            AuditLog(
                id=new_id(),
                actor_id=(
                    reminder.user_id if isinstance(reminder, Reminder) else reminder.owner_id
                ),
                action=f"reminders.{action}",
                target_type="reminder",
                target_id=reminder.id,
                meta={
                    "title": self.title_of(reminder),
                    "due_at": self.due_of(reminder).isoformat(),
                    "timezone": reminder.timezone,
                    "status": self.status_of(reminder),
                    "recurring": bool(reminder.freq),
                    **meta,
                },
            )
        )
        await self.db.flush()


def due_reminders_query(*, now: dt.datetime, limit: int) -> Select[tuple[Reminder]]:
    """Everything ready to fire, locked so two workers cannot both take it.

    Lives here rather than in the worker so the sweep and the rest of the
    module read the same table the same way. ``skip_locked`` is what makes
    running more than one worker safe: a row another worker already holds is
    passed over on this pass rather than waited for, and it is picked up on
    the next pass if that worker died mid-flight.

    The ``last_fired_at`` clause is what stops a reminder firing over and
    over. A one-off stays ``pending`` after it fires — the user still has to
    be able to snooze or complete it — so ``due_at <= now`` alone would match
    it again sixty seconds later, and every minute after that. Comparing
    against ``due_at`` rather than storing a "fired" flag means snoozing
    (which pushes ``due_at`` into the future) re-arms it with no extra
    bookkeeping.

    There is deliberately no lower bound on how late a reminder may be. One
    whose time passed while the worker was down should still arrive, because
    late beats lost — and a repeating reminder cannot pile up, since firing
    advances it to the next occurrence *after now*, skipping every instance
    that was missed rather than replaying them.
    """
    return (
        select(Reminder)
        .where(
            Reminder.status == "pending",
            # The sweep is not routed through `_owned` — it is the one query
            # that deliberately spans every user — so the soft-delete filter
            # has to be repeated here. This is the half that matters: a
            # deleted reminder the sweep still picks up is a notification
            # about something somebody removed.
            Reminder.deleted_at.is_(None),
            Reminder.due_at <= now,
            or_(Reminder.last_fired_at.is_(None), Reminder.last_fired_at < Reminder.due_at),
        )
        .order_by(Reminder.due_at.asc())
        .limit(limit)
        .with_for_update(skip_locked=True)
    )


__all__ = [
    "MAX_LIST",
    "MAX_MATCHES_SHOWN",
    "UPCOMING_DAYS",
    "ReminderService",
    "due_reminders_query",
]

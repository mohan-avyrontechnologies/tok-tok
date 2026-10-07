"""Reading sources into obligations, and moving them on as time passes.

Three entry points, all of them feeding the one engine:

    a chat message     -> read_message()
    a recording        -> read_recording()
    the clock          -> sweep()

## Why this runs beside the old path rather than replacing it

Phase 1 writes obligations *as well as* reply watches and reminders. Nothing
here is authoritative yet and nothing here notifies anybody — `sweep()`
transitions states and schedules, and stops short of delivery. That is
deliberate: the old engine is still sending reminders, and a second system
confidently nudging the same person about the same thing would be worse than
either system alone. The comparison comes first; the switchover is Phase 2.

Which is why `obligations_notify` exists as a setting and defaults to off.

## The one extra model call, and when it is skipped

Reading a message for obligations needs a second extraction, because the new
schema asks for things the old one has no field for: which open item a message
relates to, and the quoted words that justify the reading. Paying for that on
every message would be indefensible, so it happens only when one of two things
is true:

* the regex gate saw something commitment-shaped, or
* this person already has a live obligation in this conversation.

The second condition is the one that matters. "Ok, will do" trips no regex in
any language — it is two ordinary words — and it is exactly the message that
must be understood as acceptance. Without the open-items check the gate would
pass over every acceptance in the product.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.config import Settings
from toktok.core import obligations as machine
from toktok.core.commitments import triage
from toktok.db.models import (
    Conversation,
    ConversationMember,
    Message,
    Obligation,
    Profile,
    Recording,
    User,
)
from toktok.logging import get_logger
from toktok.modules.assist.service import assist_is_on
from toktok.modules.obligations.schemas import EXTRACTION_SCHEMA, passes, system_prompt
from toktok.modules.obligations.service import ObligationService
from toktok.providers.interfaces import LlmProvider

log = get_logger(__name__)

#: What the model's kind means for an obligation that already exists.
_AS_EVENT: dict[str, machine.Event] = {
    "acceptance": "accepted",
    "promise": "promised",
    "completion": "completed",
    "cancellation": "cancelled",
}

#: Kinds that start something new rather than move something existing.
_OPENS = ("assignment", "question", "promise")


class ObligationEngine:
    def __init__(self, db: AsyncSession, llm: LlmProvider) -> None:
        self.db = db
        self.llm = llm
        self.service = ObligationService(db)

    # -- chat -------------------------------------------------------------

    async def read_message(self, message_id: str) -> list[Obligation]:
        """What this message did to anybody's obligations.

        Returns the rows created or moved, which is what the caller logs. An
        empty list is the common and correct outcome: most messages are
        conversation.
        """
        message = await self.db.get(Message, message_id)
        if message is None or message.deleted_at is not None:
            return []
        if message.type == "system" or message.sender_id is None:
            return []

        conversation = await self.db.get(Conversation, message.conversation_id)
        if conversation is None or not assist_is_on(conversation):
            return []

        body = (message.body or "").strip()
        if not body:
            return []

        open_items = await self.service.open_for(
            user_id=message.sender_id, conversation_id=conversation.id
        )
        looks = triage(body)
        if not looks and not open_items:
            # Nothing commitment-shaped was said and this person owes nothing
            # here, so there is nothing an extraction could usefully find.
            return []

        sender = await self.db.get(User, message.sender_id)
        zone = (sender.timezone if sender else None) or "Asia/Kolkata"
        now = dt.datetime.now(dt.UTC)

        result = await self.llm.extract(
            system=system_prompt(now=now, timezone=zone, open_items=_describe(open_items)),
            prompt=body,
            schema=EXTRACTION_SCHEMA,
            max_tokens=500,
        )
        data = result.data
        kind = str(data.get("kind") or "none")
        confidence = float(data.get("confidence") or 0.0)
        quote = str(data.get("evidence_quote") or "").strip()

        if kind == "none" or not passes(kind, confidence):
            return []

        # A reading with no quote is a reading with no basis. Refused rather
        # than trusted, because the quote is the only thing that makes the
        # decision auditable afterwards.
        if not quote:
            log.info("obligation.unquoted", kind=kind, confidence=confidence)
            return []

        relates_to = data.get("relates_to")
        if isinstance(relates_to, str) and relates_to:
            moved = await self._move(
                relates_to, open_items, kind, data, confidence, quote, message, zone, now
            )
            return [moved] if moved else []

        if kind in _OPENS:
            created = await self._open(
                kind, data, confidence, quote, message, conversation, zone, now
            )
            return [created] if created else []
        # A completion or an acceptance that names no open item has nothing to
        # close. Creating a completed obligation from it would be recording
        # work nobody was tracking.
        return []

    async def _move(
        self,
        relates_to: str,
        open_items: list[Obligation],
        kind: str,
        data: dict[str, Any],
        confidence: float,
        quote: str,
        message: Message,
        zone: str,
        now: dt.datetime,
    ) -> Obligation | None:
        """Apply this reading to the open item the model pointed at.

        The id has to be one of the items that were handed to the model. A
        model returning an id from somewhere else is hallucinating, and acting
        on it would move an obligation in a conversation this message is not
        even in.
        """
        target = next((o for o in open_items if o.id == relates_to), None)
        if target is None:
            log.info("obligation.unknown_relation", relates_to=relates_to)
            return None
        if _AS_EVENT.get(kind) is None:
            return None
        return await self.service.apply_extraction(
            target,
            kind=kind,
            confidence=confidence,
            evidence=quote,
            source_id=message.id,
            # A reply that names its own time sets one — "yes, by Friday". One
            # that does not inherits the deadline it is accepting, which the
            # service does by leaving the existing value alone.
            deadline_at=_parse(data.get("deadline_at"), zone=zone),
            now=now,
        )

    async def _open(
        self,
        kind: str,
        data: dict[str, Any],
        confidence: float,
        quote: str,
        message: Message,
        conversation: Conversation,
        zone: str,
        now: dt.datetime,
    ) -> Obligation | None:
        task = str(data.get("task") or "").strip()
        if not task:
            return None

        if kind == "promise":
            # The speaker committed themselves. There is no assigner, and the
            # other party — if there is exactly one — is who is waiting.
            owner_id = message.sender_id or ""
            assigner_id = None
        else:
            owner_id = await self._assignee(
                conversation, message, _text_or_none(data.get("assignee_name"))
            )
            assigner_id = message.sender_id
            if not owner_id:
                # An unresolved name produces nothing. See the service
                # docstring: a row owned by "Speaker 2" is worse than no row.
                log.info("obligation.unresolved_assignee", message_id=message.id)
                return None

        deadline = _parse(data.get("deadline_at"), zone=zone)
        return await self.service.create(
            kind=kind,
            owner_id=owner_id,
            assigner_id=assigner_id,
            task=task,
            source_kind="message",
            source_id=message.id,
            conversation_id=conversation.id,
            deadline_at=deadline,
            deadline_text=_text_or_none(data.get("deadline_text")),
            timezone=zone,
            evidence=quote,
            confidence=confidence,
            now=now,
        )

    async def _assignee(
        self, conversation: Conversation, message: Message, named: str | None
    ) -> str:
        """Who was asked, or "" when that cannot be established.

        In a direct chat the answer is structural — there is exactly one other
        person — and a name is not needed. In a group it is needed, matched
        against the display names of the people actually in the room. Nothing
        is guessed from a partial match or a role.
        """
        members = list(
            await self.db.scalars(
                select(ConversationMember.user_id).where(
                    ConversationMember.conversation_id == conversation.id
                )
            )
        )
        others = [m for m in members if m != message.sender_id]
        if conversation.type == "direct":
            return others[0] if len(others) == 1 else ""
        if not named:
            return ""
        return await self._by_name(named, among=others)

    async def _by_name(self, named: str, *, among: list[str]) -> str:
        """Match a spoken name to one of these people, or give up.

        Exactly one match or nothing. Two people called Priya in a group is an
        ordinary situation, and picking the first is how somebody gets reminded
        about work that was never theirs.
        """
        if not among:
            return ""
        wanted = named.strip().casefold()
        rows = await self.db.execute(
            select(Profile.user_id, Profile.display_name).where(Profile.user_id.in_(among))
        )
        hits = [
            user_id
            for user_id, display in rows
            if display
            and (
                display.casefold() == wanted
                # A first name is how people are addressed in chat.
                or display.casefold().split(" ")[0] == wanted
            )
        ]
        return hits[0] if len(hits) == 1 else ""

    # -- recordings -------------------------------------------------------

    async def read_recording(self, recording_id: str) -> list[Obligation]:
        """The action items of a meeting, as tracked obligations.

        This is the requirement that justified building one engine rather than
        two: the action items from a recording have to land in the same table,
        with the same states and the same reminders, as a task somebody typed.
        A list of strings on a summary cannot be accepted, completed, chased or
        reassigned, which is most of what an action item is for.

        One obligation per *resolvable* person per item. A meeting where three
        people each take something on becomes three rows that move completely
        independently of one another.
        """
        recording = await self.db.get(Recording, recording_id)
        if recording is None or recording.status != "ready":
            return []

        items = [item for item in (recording.action_items or []) if isinstance(item, dict)]
        if not items:
            return []

        # Who the owner could plausibly mean. A recording is not in a
        # conversation, so the candidates are the people they share one with —
        # resolving a transcript name against the whole user table would be a
        # way to assign work to strangers.
        candidates = await self._known_to(recording.owner_id)
        owner = await self.db.get(User, recording.owner_id)
        zone = (owner.timezone if owner else None) or "Asia/Kolkata"
        created: list[Obligation] = []

        for item in items:
            task = str(item.get("what") or "").strip()
            if not task:
                continue
            named = item.get("who")
            owner_id = recording.owner_id
            assigner_id: str | None = None
            if isinstance(named, str) and named.strip():
                matched = await self._by_name(named, among=candidates)
                if matched:
                    owner_id, assigner_id = matched, recording.owner_id
                elif not _is_self(named):
                    # Somebody else took this on and we cannot say who. The
                    # owner keeps it, because a thing agreed in their meeting
                    # is theirs to chase — but it is not turned into an
                    # obligation *for* a person who was never identified.
                    log.info(
                        "obligation.unresolved_speaker",
                        recording_id=recording_id,
                        name_length=len(named),
                    )

            obligation = await self.service.create(
                kind="assignment" if assigner_id else "promise",
                owner_id=owner_id,
                assigner_id=assigner_id,
                task=task,
                source_kind="recording",
                source_id=recording_id,
                deadline_at=_parse(item.get("due_at"), zone=zone),
                deadline_text=_text_or_none(item.get("due")),
                timezone=zone,
                evidence=task,
                confidence=0.9,
            )
            if obligation is not None:
                created.append(obligation)

        log.info(
            "obligation.from_recording",
            recording_id=recording_id,
            items=len(items),
            created=len(created),
        )
        return created

    async def _policies_for(self, owner_ids: set[str]) -> dict[str, machine.Policy]:
        """One policy per person, from one query.

        Only the quiet window varies per person today. The rest of `Policy` —
        nudge intervals, lead times, caps — is the product's judgement and is
        deliberately not a user setting: an assistant whose nagging can be
        tuned to zero is one that reminds nobody of anything, and that is a
        decision to make once rather than per account.

        `notify_obligations` is read here too even though nothing yet consults
        it, because the set of people whose policy this sweep resolves is
        exactly the set delivery will need the answer for, and loading it
        twice would be two queries for one fact.
        """
        if not owner_ids:
            return {}
        rows = await self.db.execute(
            select(
                User.id,
                User.quiet_hours_enabled,
                User.quiet_start_hour,
                User.quiet_end_hour,
            ).where(User.id.in_(owner_ids))
        )
        return {
            user_id: machine.policy_for(
                quiet_hours_enabled=enabled,
                quiet_start_hour=start,
                quiet_end_hour=end,
            )
            for user_id, enabled, start, end in rows
        }

    async def _known_to(self, user_id: str) -> list[str]:
        """Everybody this person shares a conversation with."""
        mine = select(ConversationMember.conversation_id).where(
            ConversationMember.user_id == user_id
        )
        rows = await self.db.scalars(
            select(ConversationMember.user_id)
            .where(
                ConversationMember.conversation_id.in_(mine),
                ConversationMember.user_id != user_id,
            )
            .distinct()
        )
        return list(rows)

    # -- the clock --------------------------------------------------------

    async def sweep(self, *, settings: Settings, now: dt.datetime | None = None) -> dict[str, int]:
        """Move what the passage of time has changed.

        Deadlines approaching, deadlines gone, nudge caps reached. States and
        schedules only — delivery is a separate concern and in Phase 1 it is
        switched off, so this runs against production data and tells us what
        the new engine *would* have said without anybody's phone buzzing.
        """
        now = now or dt.datetime.now(dt.UTC)
        counts = {"due_soon": 0, "overdue": 0, "gave_up": 0, "nudged": 0}

        due = await self.service.due(now=now)
        # One query for every owner's preferences, not one per row. The sweep
        # is the only place in the product that touches an unbounded number of
        # people in a single pass, so it is the one place where resolving a
        # policy lazily would turn a tidy loop into a thousand round trips.
        policies = await self._policies_for({o.owner_id for o in due})

        for obligation in due:
            state = machine.state_of(obligation.state)
            deadline = obligation.deadline_at
            event: machine.Event | None = None
            # This person's quiet window, not the default one. Every other
            # interval in the policy is still the product's to set; the hours
            # somebody does not want to be disturbed in are theirs.
            policy = policies.get(obligation.owner_id, machine.DEFAULT_POLICY)

            if deadline is not None and deadline <= now and machine.can(state, "deadline_passed"):
                event = "deadline_passed"
                counts["overdue"] += 1
            elif (
                deadline is not None
                and machine.can(state, "deadline_approaching")
                and now >= machine.due_soon_at(deadline, policy)
            ):
                event = "deadline_approaching"
                counts["due_soon"] += 1
            elif state == "waiting_for_response" and _at_cap(obligation, policy):
                event = "nudge_cap_reached"
                counts["gave_up"] += 1
            elif state == "overdue" and _overdue_at_cap(obligation, policy):
                event = "overdue_cap_reached"
                counts["gave_up"] += 1

            if event is not None:
                await self.service.apply(obligation, event, actor="sweep", now=now)
                continue

            # Nothing changed state: this is a reminder coming round. The
            # count moves and the next one is scheduled; whether anybody is
            # told is `obligations_notify`, which is off in Phase 1.
            obligation.reminder_count += 1
            plan = machine.schedule_for(
                state=state,
                created_at=obligation.created_at,
                deadline_at=deadline,
                reminder_count=obligation.reminder_count,
                now=now,
                policy=policy,
            )
            obligation.next_reminder_at = plan.next_reminder_at
            counts["nudged"] += 1

        await self.db.flush()
        if counts["nudged"] and not settings.obligations_notify:
            log.info("obligation.sweep_silent", **counts)
        return counts


# -- small helpers ---------------------------------------------------------


def _describe(open_items: list[Obligation]) -> str:
    """The open items, as the model sees them.

    The id is first on each line because it is what the model has to give
    back, and `relates_to` is the whole mechanism by which a reply is attached
    to the right obligation.
    """
    lines = []
    for item in open_items:
        due = f", due {item.deadline_at.isoformat()}" if item.deadline_at else ""
        lines.append(f"- {item.id}: {item.task} [{item.state}{due}]")
    return "\n".join(lines)


def _at_cap(obligation: Obligation, policy: machine.Policy) -> bool:
    return obligation.reminder_count >= policy.max_nudges


def _overdue_at_cap(obligation: Obligation, policy: machine.Policy) -> bool:
    return obligation.reminder_count >= policy.max_overdue_nudges


def _is_self(named: str) -> bool:
    """Whether a transcript name is the speaker referring to themselves."""
    return named.strip().casefold() in {"i", "me", "myself", "we", "us"}


def _text_or_none(raw: object) -> str | None:
    text = str(raw or "").strip()
    return text[:200] or None


def _parse(raw: object, *, zone: str) -> dt.datetime | None:
    """An ISO instant from the model, or nothing.

    Nothing, rather than an approximation. A deadline the model could not
    state is a deadline nobody said out loud, and inventing one produces a
    reminder at a time that was never agreed.
    """
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        when = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        log.info("obligation.unparsed_deadline", zone=zone)
        return None
    if when.tzinfo is None:
        # A naive instant is read in the speaker's zone, not the server's.
        try:
            from zoneinfo import ZoneInfo

            when = when.replace(tzinfo=ZoneInfo(zone))
        except Exception:
            when = when.replace(tzinfo=dt.UTC)
    return when.astimezone(dt.UTC)

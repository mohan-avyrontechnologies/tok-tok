"""Reading sources into obligations, and moving them on as time passes.

Three entry points, all of them feeding the one engine:

    a chat message     -> read_message()
    a recording        -> read_recording()
    the clock          -> sweep()

## The path that *can* notify, once somebody says so

Everything needed to deliver is here: the sweep produces `Nudge` values, the
worker sends them, quiet hours defer them and an escalation reaches whoever is
waiting. None of it runs yet. `obligations_notify` is off by default and this
engine does what it has done for three phases — moves states, reschedules, and
logs what it *would* have said.

That switch is the single one, read by both halves. On, this engine delivers
and `AssistService` stops scheduling: it still reads messages and still writes
`message_intents`, because that is the audit trail and the mark shown beside a
message, and the reading was never the duplicated part. Off, the old
arrangement is exactly what runs. There is no value that makes both nudge or
neither.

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
from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.config import Settings
from toktok.core import autonomy, money, who_was_meant
from toktok.core import obligations as machine
from toktok.core import reminders as reminder_rules
from toktok.core import speakers as voices_of
from toktok.core import task_triggers as triggers
from toktok.core.commitments import triage
from toktok.core.errors import ValidationError
from toktok.db.models import (
    Conversation,
    ConversationMember,
    LedgerEntry,
    Message,
    Obligation,
    Place,
    Profile,
    Recording,
    User,
)
from toktok.logging import get_logger
from toktok.modules.assist.service import assist_is_on
from toktok.modules.contacts.naming import PeopleNaming
from toktok.modules.ledger.service import LedgerService
from toktok.modules.obligations.schemas import (
    EXTRACTION_SCHEMA,
    heard_as_money,
    passes,
    system_prompt,
)
from toktok.modules.obligations.service import ObligationService, task_key, waiting_party
from toktok.modules.places.naming import PlaceNaming
from toktok.modules.reminders.service import ReminderService
from toktok.providers.interfaces import GeocodingProvider, LlmProvider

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

#: Events only the person who owes the task may cause by speaking.
#:
#: Agreeing to do something is not a fact a third party can report. The
#: endpoints already enforce this — `accept` and `decline` go through
#: `_owned_by` — and chat has to enforce it too, because an extraction reads
#: whoever happens to be typing.
#:
#: `completed` and `cancelled` are deliberately absent. The person waiting can
#: observe that something was delivered, and either party can say the reason
#: for it went away; neither is a claim about somebody else's agreement.
_ONLY_THE_OWNER: frozenset[machine.Event] = frozenset({"accepted", "promised"})

#: Which state changes are worth telling the owner about, and what to call the
#: reason. The two moments somebody actually needs: it is nearly due, and it is
#: late. A nudge cap reached is not in here — that is an escalation, which
#: goes to the other party.
_REASON_FOR_EVENT: dict[str, str] = {
    "deadline_approaching": "deadline_approaching",
    "deadline_passed": "deadline_passed",
    # The trigger firing says it at once rather than waiting out the first
    # interval. Somebody walking through their own front door should hear
    # "bring the tiffin" then, not fifteen minutes later from the kitchen.
    "triggered": "nagging",
}


#: What to call a reminder that is simply coming round again.
#:
#: Keyed on the state, because the state is what the reminder is *about*. This
#: was the literal `"awaiting_response"` for every row that reached that
#: branch, which is how an overdue task came to be announced as "Priya is
#: waiting for your reply" — true of nothing, and the one wording a person
#: cannot make sense of.
#:
#: Anything before a deadline falls through to `deadline_approaching`:
#: `accepted`, `promised` and `due_soon` only reach that branch at one of the
#: lead times, and only the first crossing arrives as the state change that
#: says so. The second and third are this.
_REASON_COMING_ROUND: dict[str, str] = {
    "waiting_for_response": "awaiting_response",
    "overdue": "deadline_passed",
}


@dataclass(frozen=True, slots=True)
class Nudge:
    """One thing to say, to one person, about one obligation.

    Produced by the sweep and consumed by the worker, which does the sending
    outside the sweep's transaction. A value rather than a row so the delivery
    half needs no database at all: everything a socket event and a push
    notification require is already here.
    """

    user_id: str
    obligation_id: str
    kind: str
    state: str
    task: str
    deadline_at: dt.datetime | None
    deadline_label: str
    #: 'owner' or 'waiting' — what this obligation *means* to the recipient.
    role: str
    reason: str
    counterparty: str | None
    #: The place this task is tied to, when it is tied to one.
    #:
    #: Carried so the notification can say *why* it went off — "You're near
    #: Home: meet friend" rather than "You should do this now". A person who
    #: can see the reason can tell a wrong trigger at a glance; without it, a
    #: reminder that fired at the wrong place is indistinguishable from one
    #: that fired at the right place for a task they had forgotten.
    place_label: str | None = None
    #: Read off the recipient's own preferences by the sweep, so the delivery
    #: half does not need a second query to find out whether to stay quiet.
    notify_obligations: bool = True
    #: The language to read this out in, and whether to read it at all.
    #: Resolved by the sweep from the *recipient's* preferences, so the
    #: delivery half needs no second query — the same reasoning as
    #: `notify_obligations` above.
    language: str | None = None
    speak_aloud: bool = True
    #: How insistent this task is, which decides which channel it arrives on.
    #:
    #: Carried on the nudge rather than re-read by the worker, because the
    #: worker has a `Nudge` and not a row — and because the channel decision
    #: belongs with the decision that produced the nudge.
    importance: str = "normal"


@dataclass(frozen=True, slots=True)
class Prefs:
    """What one person has asked for, as the sweep needs it.

    The policy carries their quiet window; the flag is their opt-out from
    being chased about commitments at all. Loaded together because the sweep
    resolves both for the same set of people and two queries for one fact
    would be one too many.
    """

    policy: machine.Policy
    notify_obligations: bool = True
    #: What to read a nudge out in. Their chosen language, not the owner's —
    #: a task assigned in Telugu is still announced in English to somebody
    #: who reads the app in English, the same rule the message path follows.
    language: str | None = None
    #: Whether they want anything read out at all. One switch for the whole
    #: product, not one per feature.
    announce_enabled: bool = True


#: What somebody who has never touched their settings gets. Identical to the
#: values that were hardcoded before preferences existed.
DEFAULT_PREFS = Prefs(policy=machine.DEFAULT_POLICY, notify_obligations=True)


@dataclass(frozen=True)
class Moved:
    """One obligation that changed hands when the voices were identified."""

    obligation: Obligation
    previous_owner_id: str


@dataclass(frozen=True)
class Reattribution:
    """What identifying the voices did to the tasks already found.

    `left_alone` is the interesting number. It counts the tasks that *should*
    have moved and did not, because somebody had already accepted or finished
    them — see `reattribute`.
    """

    moved: list[Moved]
    left_alone: int


@dataclass(frozen=True, slots=True)
class Attribution:
    """Whose task an action item is, as far as the evidence goes.

    `for_text` is the interesting field. It is set when the item names
    somebody the product could not settle on — two Haris, or nobody called
    Hari — and it means the row stays with whoever recorded it while asking
    which one. `owner_id` is then the recorder, and `assigner_id` is null,
    because nobody has been assigned anything yet.

    That last part is load-bearing rather than tidy: `ObligationService.create`
    reads `assigner_id` to decide whether a row needs somebody's consent
    before it can chase them, and a row that is still a question about *who*
    must not already be waiting on an answer from them.
    """

    owner_id: str
    assigner_id: str | None
    for_text: str | None = None


class ObligationEngine:
    def __init__(
        self, db: AsyncSession, llm: LlmProvider, geocoder: GeocodingProvider | None = None
    ) -> None:
        self.db = db
        self.llm = llm
        #: For settling a place a task named, without asking anybody.
        #:
        #: Optional, and None is a working configuration rather than a
        #: degraded one: the task is still created, it simply names a place
        #: nobody has matched yet and the row offers to fix it. That is also
        #: what every caller written before this got, so nothing had to be
        #: updated to keep working.
        self.geocoder = geocoder
        self.service = ObligationService(db)
        #: Ledger entries this instance created, for the caller to announce.
        #:
        #: Instance state rather than a return value because the two readings
        #: that produce entries return different things — `read_message`
        #: returns obligations and `read_money` returns entries — and the
        #: worker needs the same list from both. Safe because an engine is
        #: constructed per job and never shared.
        #:
        #: The announcement cannot happen in here: it is a push, and pushes
        #: go out after the transaction commits. See `_deliver` in the worker
        #: for why that ordering is not negotiable.
        self.noted_money: list[LedgerEntry] = []

    async def _settle_place(self, obligation: Obligation) -> None:
        """Give a task that named a place somewhere to fire, and a trigger.

        Both halves, because either alone is a task that cannot work: a
        place with no trigger is never watched, and a trigger with no place
        can never fire.

        There is no confirmation card now. A task that named a place either
        arrives ready or arrives saying it could not be matched, and the row
        carries Change place either way.

        `arrive` and not `leave`: "meet Rahul near Aminpur" is somewhere to
        be when reminded. Leaving is a different sentence and the extraction
        does not distinguish them yet, so the common reading is the one
        taken — and it is one tap to change.
        """
        if self.geocoder is None or not obligation.place_text or obligation.place_id:
            return
        place = await PlaceNaming(self.db, self.geocoder).settle(
            user_id=obligation.owner_id, said=obligation.place_text
        )
        if place is None:
            return
        obligation.place_id = place.id
        obligation.trigger = "arrive"
        await self.db.flush()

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

        # Money first, and independently of the task verdict.
        #
        # Before the `kind` gate, deliberately. A debt and a commitment are
        # different facts about one sentence: "here is the 2000 I owe you"
        # settles a debt and commits to nothing, so `kind` is 'none' and the
        # function used to return immediately — which is why the ledger saw
        # nothing from chat at all. Reading it here means a message can
        # produce a ledger entry, an obligation, both, or neither.
        await self._read_message_money(message, conversation, data, quote)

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

    async def _read_message_money(
        self,
        message: Message,
        conversation: Conversation,
        data: dict[str, Any],
        quote: str,
    ) -> LedgerEntry | None:
        """A debt stated in a message, in the *recipient's* ledger.

        ## Whose ledger, and why only one

        The entry goes to the person who did not send the message. The sender
        said it — they are not the one who needs reminding, and a
        notification quoting somebody's own sentence back at them is noise.
        The recipient is the one who will have forgotten in a month.

        One entry rather than a mirrored pair in both ledgers. A pair would
        keep the two sides agreeing, and it would also double the blast
        radius of a wrong reading in the one domain where a wrong row costs
        the most. The sender can write their side by hand; they already know.

        ## Direct conversations only

        "I will give you 2000" needs a "you". In a group of five there is no
        single recipient, and guessing one would put a debt against the wrong
        name — which is the specific failure this whole module is written to
        avoid. A group message with money in it is read for its task and left
        alone for its money.

        ## The direction is flipped

        The extraction reports the direction from the *sender's* side, which
        is the only side it can see in the text: "I will give you 2000" is
        `owed_by_me` for Hari. In the recipient's ledger that same fact is
        `owed_to_me`. Getting this backwards would ask somebody for money
        they are owed, so it is one explicit flip in one place, with a test.
        """
        said = data.get("money")
        if not isinstance(said, dict):
            return None

        confidence = _confidence_of(said)
        if not heard_as_money(confidence):
            log.info(
                "ledger.below_bar",
                message_id=message.id,
                confidence=round(confidence, 3),
            )
            return None

        if said.get("settles") is True:
            # Money that has already moved is not a new debt. It would be
            # better still to find the open entry and record a payment
            # against it, which needs matching a sentence to a row — a
            # judgement this cannot make safely yet, and recording a *debt*
            # for a repayment would be exactly backwards.
            log.info("ledger.settlement_not_recorded", message_id=message.id)
            return None

        members = await self._members_of(conversation.id)
        others = [member for member in members if member != message.sender_id]
        if conversation.type != "direct" or len(others) != 1:
            log.info(
                "ledger.no_single_recipient",
                message_id=message.id,
                kind=conversation.type,
                others=len(others),
            )
            return None
        recipient = others[0]

        # The flip. See the docstring.
        theirs = money.direction_of(said.get("direction"))
        if theirs is None:
            return None
        mine = money.OWED_TO_ME if theirs == money.OWED_BY_ME else money.OWED_BY_ME

        sender_name = await self.db.scalar(
            select(Profile.display_name).where(Profile.user_id == message.sender_id)
        )
        try:
            entry = await LedgerService(self.db).create(
                owner_id=recipient,
                direction=mine,
                amount=said.get("amount"),
                currency=said.get("currency") or "INR",
                counterparty_id=message.sender_id,
                counterparty_name=sender_name,
                note=_text_or_none(said.get("note")),
                source_kind="message",
                source_id=message.id,
                evidence=quote or None,
                confidence=confidence,
                auto=True,
            )
        except ValidationError as exc:
            log.info("ledger.unreadable", message_id=message.id, reason=str(exc))
            return None

        if entry is not None:
            self.noted_money.append(entry)
            log.info("ledger.from_message", message_id=message.id, entry_id=entry.id)
        return entry

    async def _members_of(self, conversation_id: str) -> list[str]:
        rows = await self.db.scalars(
            select(ConversationMember.user_id).where(
                ConversationMember.conversation_id == conversation_id
            )
        )
        return list(rows)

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
        event = _AS_EVENT.get(kind)
        if event is None:
            return None
        if event in _ONLY_THE_OWNER and target.owner_id != message.sender_id:
            # The consent rule, held on the path that could quietly route
            # around it.
            #
            # `open_for` hands the model every unfinished row either party is
            # on, which is what lets B's "ok" accept the task A gave them. It
            # also means A's own "ok, thanks" is read against the same row —
            # and accepting it would be A agreeing on B's behalf, through a
            # sentence A typed, with no endpoint involved. `/accept` refuses
            # that; without this, chat did not.
            log.info(
                "obligation.not_theirs_to_answer",
                obligation_id=target.id,
                kind=kind,
                said_by=message.sender_id,
            )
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

        #: Who it is for, when that could not be settled to a person. Set
        #: only in the branch below.
        for_text: str | None = None
        #: Who is owed it, for a promise made to one person. Empty for an
        #: assignment, where the assigner already carries that.
        owed_to: list[str] = []
        if kind == "promise":
            # The speaker committed themselves. There is no assigner — nobody
            # handed them the work — but there is somebody waiting for it,
            # and until now that comment described an intention rather than
            # the code: `waiting_ids` was derived from `assigner_id`, which is
            # null here, so it came out empty.
            #
            # The consequence was that "I'll send the deck by Friday" said to
            # one person left them with nothing. Not in their Theirs, no
            # reminder before the deadline, and no word when it passed —
            # they had to remember unaided that somebody had promised them
            # something, which is the thing this product exists to replace.
            #
            # Exactly one other person, and the limit is the point: in a
            # group "I'll send the deck" is said to the room, and picking one
            # of them to start chasing on would be inventing an audience. A
            # promise in a group is still tracked, still chased on the owner
            # — it simply has nobody owed it.
            owner_id = message.sender_id or ""
            assigner_id = None
            others = [m for m in await self._members_of(conversation.id) if m != owner_id]
            if len(others) == 1:
                owed_to = others
        else:
            meant = await self._assignee(
                conversation, message, _text_or_none(data.get("assignee_name"))
            )
            if meant.settled:
                owner_id = meant.user_id or ""
                assigner_id = message.sender_id
            elif not meant.said:
                # Nobody was named at all, which is not the same question.
                #
                # "Please get this done by 11" in a group assigns somebody
                # unnamed, and there is nothing to ask about: a "which one?"
                # card needs a name to be asking *about*. Keeping it would
                # put a task the sender never promised onto the sender's own
                # list, silently, which is the failure the whole feature is
                # written to avoid — just pointed at a different person.
                log.info("obligation.nobody_named", message_id=message.id)
                return None
            else:
                # Two people with that name, or nobody with it. The task
                # stays with whoever said it, labelled "for Hari — which
                # one?", and hands over when they pick.
                #
                # This used to return `None`, so a commitment somebody made
                # out loud left no trace at all because a name was shared.
                # Nothing is guessed either: the better-scoring Hari is a
                # coin toss, and the cost of losing it lands on whichever of
                # them it was not.
                #
                # No assigner, because nobody has been assigned anything yet.
                # That matters beyond tidiness — `create` reads `assigner_id`
                # to decide whether a row needs somebody's consent, and a row
                # that is still a question about *who* must not already be
                # waiting on them.
                owner_id = message.sender_id or ""
                assigner_id = None
                for_text = meant.said or _text_or_none(data.get("assignee_name"))
                log.info(
                    "obligation.who_is_unsettled",
                    message_id=message.id,
                    shortlisted=len(meant.shortlist),
                )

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
            # Live, at the thresholds in `schemas.THRESHOLDS`, exactly as
            # before — this path has been creating tasks from chat messages
            # for weeks and people are relying on it, so its bar is
            # deliberately left where it is.
            #
            # What is new is that the rows now say nobody was asked, which is
            # what gives them an undo and a line saying where they came from.
            # That was the actual complaint: not that the product acted, but
            # that it acted silently.
            #
            # A promise the sender made about themselves goes live. An
            # assignment or a question aimed at somebody else waits for that
            # person's Accept, which `create` decides from `assigner_id` —
            # set, three lines up, to the sender for exactly those two kinds.
            auto=True,
            for_text=for_text,
            # Who is owed it, when that is one identifiable person. See the
            # promise branch above.
            owed_to=owed_to,
            now=now,
        )

    async def answered_by(self, message: Message) -> int:
        """Any message from the awaited person settles what they were asked.

        *Any* message, deliberately, and only for a `question`.

        Judging whether a particular reply actually answered the question
        would mean a model call on every message in every watched chat, and
        would still be wrong sometimes. Closing eagerly is wrong in the cheap
        direction: the cost is a nudge that does not happen, against the cost
        of chasing somebody about a thing they already answered — which is
        how an app gets muted. The same reasoning the old `ReplyWatch` was
        built on, which is where this sentence comes from.

        Scoped to `question` and not to an assignment, and that distinction
        is the point. An ask is settled by a reply; a task is settled by
        doing it. "ok thanks" in a chat where somebody also owes you a deck
        must not silence the deck.

        Returns how many were settled, for the log line.
        """
        if not message.conversation_id or not message.sender_id:
            return 0
        rows = list(
            await self.db.scalars(
                select(Obligation).where(
                    Obligation.conversation_id == message.conversation_id,
                    Obligation.owner_id == message.sender_id,
                    Obligation.kind == "question",
                    Obligation.state == "waiting_for_response",
                    Obligation.deleted_at.is_(None),
                )
            )
        )
        for row in rows:
            # The chase stops; the row does not change state.
            #
            # A column rather than a transition, for the reason
            # `snoozed_until` and `paused_at` are columns: `state` says where
            # the *work* has got to, and "they replied" is not a verdict on
            # the work. Reading "answered" as `accepted` would record an
            # agreement nobody made — a reply saying "no, I can't" would
            # become a promise.
            row.answered_at = row.answered_at or dt.datetime.now(dt.UTC)
            row.next_reminder_at = None
        if rows:
            await self.db.flush()
            log.info(
                "obligation.question_answered",
                message_id=message.id,
                settled=len(rows),
            )
        return len(rows)

    async def _assignee(
        self, conversation: Conversation, message: Message, named: str | None
    ) -> who_was_meant.Meant:
        """Who was asked, or why that is still a question.

        In a direct chat the answer is structural — there is exactly one
        other person — and a name is not needed. That is the strongest
        contextual signal the product has, and it is why a name said in a
        direct chat almost never needs asking about.

        In a group it is matched against the people actually in the room,
        which is the same signal in a weaker form. When two of them share a
        name, this says so rather than picking: the caller keeps the task and
        asks which one.
        """
        members = list(
            await self.db.scalars(
                select(ConversationMember.user_id).where(
                    ConversationMember.conversation_id == conversation.id
                )
            )
        )
        others = [m for m in members if m != message.sender_id]
        said = (named or "").strip()
        if conversation.type == "direct" and len(others) == 1:
            # Structural, and it does not matter what name was said — there
            # is one other person in the room and they are who "you" means.
            return who_was_meant.Meant(
                said=said, user_id=others[0], reason="the only other person in this chat"
            )
        if not said:
            return who_was_meant.Meant(said="", user_id=None, reason="nobody was named")
        return await self._who_was_meant(said, among=others, asked_by=message.sender_id or "")

    async def _who_was_meant(
        self, named: str, *, among: list[str], asked_by: str
    ) -> who_was_meant.Meant:
        """Match a written name to one of these people, or say why not.

        Returns the whole answer rather than the winner. This was
        `_by_name -> str`, which gave `""` for three different situations —
        two Haris, nobody called Hari, and a match too weak to use — and the
        callers could do nothing but drop the row. Which is how a commitment
        somebody said out loud came to leave no trace because a name was
        ambiguous.

        Through `core/resolver.py`, which is the same five-signal matcher voice
        routing uses — exact, phonetic across scripts, trigram overlap, and the
        separation check that makes two people called Priya produce nothing.

        This used to be a casefold comparison against the display name and its
        first word. That is correct for "Uday" against "Uday Kumar" and wrong
        for everything this product exists for: `ఉదయ్`, `Udai`, a surname on
        its own, a nickname somebody actually goes by. The resolver already
        handled all of those for spoken names and was not reachable from here,
        so the strongest matcher in the codebase was sitting unused next to the
        weakest one.

        What a name is matched against — full names, nicknames, the asker's
        own aliases, and how much they talk to each candidate — is
        `PeopleNaming.candidates`, shared with the picker that answers this
        question afterwards. The order those signals are consulted in is
        `core/who_was_meant.py`.

        **The auto-send bar is deliberately not applied**, and that is the
        one difference from voice routing worth repeating here.

        **The auto-send bar is deliberately not applied.** `resolve` refuses a
        lone good-but-not-certain match at 0.82, because voice routing's next
        act is to *send a message to that person* and the cost of being wrong
        is a private thought delivered to a stranger. Nothing is sent here: the
        cost of being wrong is a row in somebody's list that they can cancel in
        one tap, and the cost of refusing is losing the assignment entirely. So
        `auto_send_confidence` is lowered to `MIN_CONFIDENCE`, which collapses
        that one branch and leaves every other refusal exactly where it was.

        What still refuses to *decide*, and must keep refusing:

        * **Two people with the same name.** Maximum confidence in two
          different people at once is the most dangerous state this matcher
          can be in. It no longer costs the row, though — the task stays with
          whoever was speaking and asks which one.
        * **A name nobody has.** "Rahul", "Speaker 2", "the team" all score 0
          and come back `unresolved`.
        * **A weak match.** Below 0.55 is still nothing.

        Measured, rather than assumed: against a display name of "Uday Kumar",
        "Uday" scores 0.90, "Udai" 0.74, and both `ఉదయ్` and `उदय` 0.74 — the
        cross-script cases the old comparison could not match at all. "Udhay"
        scores 0.18 and is *not* matched; the aspirated spelling breaks the
        metaphone, and that is a resolver limitation rather than a bar to
        lower, because 0.18 is indistinguishable from noise.
        """
        spoken = (named or "").strip()
        if not spoken or not among:
            return who_was_meant.Meant(said=spoken, user_id=None, reason="nobody to match against")

        meant = await PeopleNaming(self.db).settle(spoken, among=among, asked_by=asked_by)
        if not meant.settled:
            # Logged without the name: a message body is somebody's
            # conversation, and a name is the most identifying part of it.
            log.info(
                "obligation.name_unresolved",
                among=len(among),
                shortlisted=len(meant.shortlist),
                nobody=meant.nobody_matched,
            )
        return meant

    # -- recordings -------------------------------------------------------

    async def _attribute(
        self,
        item: dict[str, Any],
        *,
        recording: Recording,
        voices: dict[str, voices_of.Voice],
        candidates: list[str],
    ) -> Attribution:
        """Whose action item this is, and who it is *for* when that is unclear.

        Returned as a record rather than the `(owner_id, assigner_id)` tuple
        this was, because there is a third answer now: a name that matched
        two people, or nobody. That used to collapse into "the recorder's own
        task", silently — "Hari will send the deck" read back as something
        you owed, with nothing on the row to say a name had gone unmatched.

        Four sources of evidence, strongest first, and the order is the whole
        of the design.

        **The speaker map**, when the person has filled one in. They were in
        the room. Nothing else here comes close, which is why it outranks even
        the extraction's own `for_me`: a model deciding from a display name
        whether a sentence sounded like it was addressed to the reader is a
        guess, and "Speaker 2 is Hari" is not.

        **A voice mapped to somebody who is not in the app** — the landlord,
        a doctor — resolves to a person who cannot own anything here, so the
        recording's owner keeps the task. That is what happened before too;
        the difference is that it is now a known answer rather than a failed
        lookup, and the screen can say whose it was.

        **`for_me`**, the extraction's answer, which is still the only
        evidence available for a recording nobody has identified voices in —
        which is every recording until somebody does, and most of them after.

        **The name matcher**, unchanged: the five-signal resolver over the
        people the owner shares a conversation with.

        And when none of them settles it, the owner keeps it, because a thing
        agreed in their meeting is theirs to chase. The one thing this never
        does is hand work to somebody on a weak match — a task assigned to a
        person who never agreed to it is worse than a task with the wrong
        label on it.
        """
        named = item.get("who")
        said = named if isinstance(named, str) else None

        voice = voices_of.resolve(said, voices)
        if voice is not None:
            if voice.user_id and voice.user_id != recording.owner_id:
                return Attribution(voice.user_id, recording.owner_id)
            # Either the owner's own voice, or a named person with no account.
            return Attribution(recording.owner_id, None)

        if item.get("for_me") is True:
            return Attribution(recording.owner_id, None)

        if said and said.strip():
            meant = await self._who_was_meant(said, among=candidates, asked_by=recording.owner_id)
            if meant.settled:
                return Attribution(meant.user_id or "", recording.owner_id)
            if not _is_self(said):
                # Somebody else took this on and we cannot say who. Worth a
                # line: it is the measure of how much the speaker map is
                # needed, and it is the case the map exists to remove.
                log.info(
                    "obligation.unresolved_speaker",
                    recording_id=recording.id,
                    name_length=len(said),
                    identified=bool(voices),
                    shortlisted=len(meant.shortlist),
                )
                # Kept with the recorder, and labelled with who it is for.
                #
                # It used to become the recorder's own task silently, which
                # is a quiet way of being wrong: "Hari will send the deck"
                # read back as something *you* owe, with nothing on the row
                # to say a name had gone unmatched. Now the row says "for
                # Hari — which one?" and hands over when picked.
                #
                # No assigner. Nobody has been assigned anything yet, and
                # `create` reads `assigner_id` to decide whether a row is
                # waiting on somebody's consent — a row still asking *who*
                # must not already be waiting on them.
                return Attribution(recording.owner_id, None, for_text=said.strip()[:120])
        return Attribution(recording.owner_id, None)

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
        # Who each voice belongs to, when the person has said. Usually empty
        # here — this runs seconds after the transcript exists, before
        # anybody has opened it — which is why `reattribute` exists to do
        # this again once they have.
        voices = voices_of.read_map(recording.speakers)
        created: list[Obligation] = []

        for item in items:
            task = str(item.get("what") or "").strip()
            if not task:
                continue
            whose = await self._attribute(
                item, recording=recording, voices=voices, candidates=candidates
            )
            importance = str(item.get("importance") or "normal")
            # Act. There is no longer an "or ask".
            #
            # Every action item from a recording used to arrive as a
            # suggestion unless a confidence score and two refusals let it
            # through, and the result was a product that asked: four items
            # out of one meeting was four cards, and a card is the form this
            # is supposed to replace.
            #
            # What decides whether a thing is written down at all is still
            # `schemas.passes`, one layer up. What is gone is the second,
            # higher bar between "recorded" and "acted on" — see
            # `core/autonomy.py`, including what was given up with it.
            obligation = await self.service.create(
                kind="assignment" if whose.assigner_id else "promise",
                owner_id=whose.owner_id,
                assigner_id=whose.assigner_id,
                # The name it could not settle, when there was one. Null
                # otherwise, which is every ordinary row.
                for_text=whose.for_text,
                task=task,
                source_kind="recording",
                source_id=recording_id,
                deadline_at=_parse(item.get("due_at"), zone=zone),
                deadline_text=_text_or_none(item.get("due")),
                timezone=zone,
                evidence=task,
                confidence=_confidence_of(item),
                importance=importance,
                place_text=_text_or_none(item.get("where")),
                # Nobody was asked, which is what earns the row its
                # "Added: …" line, its undo and its "Not a task" action.
                #
                # Whether it is *live* is not decided here. `create` reads it
                # off the attribution: a task about the person who made the
                # recording goes live immediately, and one about anybody else
                # waits for their Accept. The rule lives there so that both
                # this path and the chat path get it without having to
                # remember — see `ObligationService.create`.
                auto=True,
            )
            if obligation is not None:
                await self._settle_place(obligation)
                created.append(obligation)

        log.info(
            "obligation.from_recording",
            recording_id=recording_id,
            items=len(items),
            created=len(created),
            # The other half of the same question. `with_place` on
            # `recordings.ready` says the extraction captured a place; this
            # says it reached a task. The two disagreeing is the one case
            # neither log alone could show.
            with_place=sum(1 for row in created if row.place_text),
        )
        return created

    async def read_money(self, recording_id: str) -> list[LedgerEntry]:
        """The debts a recording mentioned, as ledger entries.

        Beside `read_recording` rather than inside it, because the two have
        different failure modes and must not share one. An amount this cannot
        parse should cost the ledger one row, not cost the meeting its action
        items.

        ## Why these are created rather than suggested

        A ledger entry has no suggested state and does not need one. An
        obligation that nobody has agreed to must not nag, which is what the
        confirmation gate is for — but a debt does nothing on its own: it
        sits in one person's own ledger, never appears on the counterparty's
        side and never notifies them. So the confirmation is the notification
        that announces it, with an undo on the tap, which is the design
        agreed in the assessment: zero friction, and no ledger quietly
        accumulating things nobody agreed to.

        The bar is `autonomy.ACT_ON_MONEY` and it is higher than the one for
        tasks. "X should give me 2,000" said sarcastically, or misheard from
        "two minutes", is the failure being guarded against.

        ## Chasing

        A debt with a date on it also becomes an obligation, so the proven
        sweep nudges about it instead of a second reminder path being written
        for money. "Hari owes you ₹2,000 by Friday" is a thing to chase, and
        a thing to chase is an obligation — that is what the one table is
        for. A debt with no date is recorded and not chased, because there is
        nothing to be late for.
        """
        recording = await self.db.get(Recording, recording_id)
        if recording is None or recording.status != "ready":
            return []

        said = [item for item in (recording.money or []) if isinstance(item, dict)]
        if not said:
            return []

        candidates = await self._known_to(recording.owner_id)
        owner = await self.db.get(User, recording.owner_id)
        zone = (owner.timezone if owner else None) or "Asia/Kolkata"
        ledger = LedgerService(self.db)
        created: list[LedgerEntry] = []

        for index, item in enumerate(said):
            confidence = _confidence_of(item)
            if not heard_as_money(confidence):
                # Dropped rather than kept as a suggestion. A ledger with a
                # pending tray is a ledger nobody reconciles, and the
                # transcript is still on screen for anybody who wants to add
                # the row themselves.
                log.info(
                    "ledger.below_bar",
                    recording_id=recording_id,
                    confidence=round(confidence, 3),
                )
                continue

            named = str(item.get("who") or "").strip()
            # Never assigned to either, when two people answer to the name.
            #
            # A ledger entry linked to the wrong account is the worst of the
            # three things a shared name can spoil: it nets into a balance,
            # and a balance quietly says somebody owes money they do not. So
            # an unsettled name leaves `counterparty_id` null and keeps the
            # words — the entry still reads "Hari", still shows in the
            # ledger, still chases — and the row offers the pick.
            #
            # Safe by construction further down: `LedgerService` keys
            # balances on `name:Hari` rather than an account when there is no
            # id, so an unlinked entry cannot net against a linked one.
            meant = (
                await self._who_was_meant(named, among=candidates, asked_by=recording.owner_id)
                if named
                else None
            )
            try:
                entry = await ledger.create(
                    owner_id=recording.owner_id,
                    direction=str(item.get("direction") or ""),
                    amount=item.get("amount"),
                    currency=item.get("currency") or "INR",
                    counterparty_id=meant.user_id if meant else None,
                    # The name as said, always — it is what the row reads as,
                    # and most counterparties are not accounts.
                    counterparty_name=named or None,
                    note=_text_or_none(item.get("note")),
                    due_at=_parse(item.get("due_at"), zone=zone),
                    due_text=_text_or_none(item.get("due")),
                    source_kind="recording",
                    # Per item, not per recording: one meeting can mention two
                    # debts, and they must dedupe apart.
                    source_id=f"{recording_id}:{index}",
                    evidence=_text_or_none(item.get("note")) or named,
                    confidence=confidence,
                    auto=True,
                )
            except ValidationError as exc:
                # One unreadable debt costs one row. The service refuses
                # amounts, currencies and directions it cannot make sense of,
                # and that refusal is the feature — see `core/money.py`.
                log.info("ledger.unreadable", recording_id=recording_id, reason=str(exc))
                continue
            if entry is None:
                continue
            created.append(entry)
            self.noted_money.append(entry)

            if entry.due_at is not None:
                # Chased through the one table that knows how, rather than a
                # second nudge path for money. Created like everything
                # else now: the entry and the chase arrive together, and the
                # row says it was added automatically.
                await self.service.create(
                    kind="promise" if entry.direction == money.OWED_BY_ME else "assignment",
                    owner_id=recording.owner_id,
                    assigner_id=None,
                    task=_chase_text(entry),
                    source_kind="ledger",
                    source_id=entry.id,
                    deadline_at=entry.due_at,
                    deadline_text=entry.due_text,
                    timezone=zone,
                    evidence=entry.evidence,
                    confidence=confidence,
                    # The recorder's own chase about their own money, so
                    # there is no assigner and nothing to wait for.
                    auto=True,
                )

        log.info(
            "ledger.from_recording",
            recording_id=recording_id,
            mentioned=len(said),
            created=len(created),
        )
        return created

    async def reattribute(self, recording_id: str) -> Reattribution:
        """Re-decide who the tasks from this recording belong to.

        Called when somebody fills in the speaker map, which is always
        *after* the action items were found and turned into rows — the
        transcript has to exist before anybody can say whose voices are in
        it. So this is the second half of the feature, and without it
        identifying the speakers would change the transcript's labels and
        leave every task attributed by the guess it was trying to replace.

        ## A correction, not a reassignment

        `ObligationService.reassign` closes the original with a `reassigned`
        event and opens a replacement in `waiting_for_response`. That is
        right for what it models — a person handing work to somebody else,
        which is a real event in both their histories. It is wrong here. A
        suggestion was never agreed to by anybody; there is no history to
        preserve and nothing to hand over. Running it through `reassign`
        would write a transfer that never happened and, worse, would start
        nudging the new owner about a task they have not seen.

        So a suggested row is edited: new owner, new assigner, new kind, same
        `suggested` state. Nothing is scheduled and nobody is nudged, which
        is exactly what the suggestion gate is for.

        ## What is deliberately left alone

        Anything past `suggested`. Somebody has looked at that task and
        accepted it, scheduled it, or finished it, and the row has their
        decision in it. Silently moving an accepted commitment to another
        person on the strength of a speaker label edited afterwards would
        undo a decision a person made, which is a worse failure than a task
        sitting with the wrong owner — and they can still reassign it
        themselves, which writes the transfer honestly.

        Counting them rather than hiding them: the caller tells the person
        how many did not move, because a screen that silently does three of
        five things is how trust in this feature would be lost.

        Re-running `read_recording` instead of this would not work, and the
        reason is worth stating: its dedupe key is
        `(source, source_id, owner, task)`, so an item that should change
        hands does not match the existing row under the old owner and a
        *second* row is created. Two suggestions for one sentence.
        """
        recording = await self.db.get(Recording, recording_id)
        if recording is None:
            return Reattribution(moved=[], left_alone=0)

        items = [item for item in (recording.action_items or []) if isinstance(item, dict)]
        if not items:
            return Reattribution(moved=[], left_alone=0)

        rows = await self.service.for_source(source_kind="recording", source_id=recording_id)
        by_key: dict[str, list[Obligation]] = {}
        for row in rows:
            by_key.setdefault(row.task_key, []).append(row)

        voices = voices_of.read_map(recording.speakers)
        candidates = await self._known_to(recording.owner_id)
        moved: list[Moved] = []
        left_alone = 0

        for item in items:
            task = str(item.get("what") or "").strip()
            if not task:
                continue
            # The task text is the only link between an action item and the
            # row it produced, and it is the same normalisation `create` dedupes
            # on, so this matches whatever that matched.
            found = by_key.get(task_key(task), [])
            if len(found) != 1:
                # None: the item never became a row — it was below the bar, or
                # this recording predates the engine. Several: two rows share
                # one sentence under different owners, which this cannot tell
                # apart and will not guess at.
                continue
            row = found[0]

            whose = await self._attribute(
                item, recording=recording, voices=voices, candidates=candidates
            )
            owner_id, assigner_id = whose.owner_id, whose.assigner_id
            if owner_id == row.owner_id:
                # Nothing changed hands. It may still have become *settled*,
                # though: naming a speaker answers "which Hari?" for a row
                # that was already theirs, and leaving the label on it would
                # make the row go on asking a question that has been
                # answered.
                #
                # Cleared without counting as a move. `moved` is reported to
                # the person as tasks that went to somebody else, and a row
                # whose owner is the same before and after did not go
                # anywhere — saying it did is how "2 tasks moved" appears
                # after an edit that moved nothing.
                if row.for_text and not whose.for_text:
                    row.for_text = None
                    row.assigner_id = assigner_id
                    await self.db.flush()
                continue
            if not autonomy.can_undo(
                auto_created=row.auto_created_at is not None,
                state=row.state,
                reminder_count=row.reminder_count,
            ):
                # Somebody has engaged with this one. The test used to be
                # "is it still a suggestion", which meant the same thing
                # while suggestions existed: a row nobody had looked at.
                #
                # `can_undo` asks that question directly — created without
                # anybody being asked, still in the state it was born in,
                # and never having interrupted anyone — so the rule survives
                # the gate that used to express it. A task somebody accepted
                # or has already been nagged about keeps its owner.
                left_alone += 1
                continue

            previous = row.owner_id
            row.owner_id = owner_id
            row.assigner_id = assigner_id
            # Naming the speakers is how an unsettled name gets settled, so
            # the label has to clear when it does — a row still reading "for
            # Hari — which one?" after the question has been answered is a
            # question nobody can dismiss.
            row.for_text = whose.for_text
            row.kind = "assignment" if assigner_id else "promise"
            row.waiting_ids = [assigner_id] if assigner_id and assigner_id != owner_id else []
            # The state follows the attribution, because consent does.
            #
            # Naming the speakers can move a task either way across the one
            # line the product still draws. A task that was mine and turns
            # out to be Rahul's must stop being live — it is on his list now
            # and he has not seen it. One that was attributed to Rahul and
            # turns out to be mine has nothing left to wait for.
            #
            # Safe because of the `can_undo` guard above: this is only
            # reached for a row nobody has engaged with and nothing has
            # reminded anybody about, so there is no decision being rewritten
            # and no schedule to tear down.
            #
            # The three outcomes are the same three `create` chooses from, and
            # for the same reasons — including keeping `promised` for a task
            # with a deadline, which is what distinguishes work that is due
            # from work that is merely agreed to.
            if assigner_id:
                row.state = "suggested"
            elif row.deadline_at is not None:
                row.state = "promised"
            else:
                row.state = "accepted"
            await self.db.flush()
            # Logged as a transition from the state to itself, which is
            # the truth: the state did not change, the attribution did. The
            # actor is the person who filled the map in, not the model.
            await self.service.log_event(
                row,
                event="reattributed",
                from_state=row.state,
                to_state=row.state,
                actor="person",
                actor_id=recording.owner_id,
                evidence=f"speaker map: {previous} -> {owner_id}",
            )
            moved.append(Moved(obligation=row, previous_owner_id=previous))

        log.info(
            "obligation.reattributed",
            recording_id=recording_id,
            identified=len(voices),
            moved=len(moved),
            left_alone=left_alone,
        )
        return Reattribution(moved=moved, left_alone=left_alone)

    async def _prefs_for(self, user_ids: set[str]) -> dict[str, Prefs]:
        """One set of preferences per person, from one query.

        Two things vary per person: the quiet window, and how long a task
        with no time and no place waits before it starts asking. The rest of
        `Policy` — nudge intervals, lead times, caps — is the product's
        judgement and is deliberately not a user setting: an assistant whose
        nagging can be tuned to zero is one that reminds nobody of anything,
        and that is a decision to make once rather than per account.

        The open-task delay is the exception because it is a different kind
        of question. The intervals are *how insistently* to chase, which is
        the product's call; this is *whether to chase at all*, which is the
        person's.

        Covers everybody who might be *told*, not just the owners. An
        escalation goes to whoever is waiting, and reading their opt-out after
        the batch had been resolved would be the N+1 this exists to avoid.
        """
        if not user_ids:
            return {}
        rows = await self.db.execute(
            select(
                User.id,
                User.quiet_hours_enabled,
                User.quiet_start_hour,
                User.quiet_end_hour,
                User.notify_obligations,
                # Added for the spoken half. In this query rather than a
                # second one for the same reason the opt-out is: the sweep
                # resolves every recipient here, and reading a preference
                # afterwards per nudge is the N+1 this method exists to avoid.
                User.announce_enabled,
                User.preferred_language,
                # How long an open task waits before it starts asking. Here
                # rather than in a second query for the same reason as the
                # rest: the sweep resolves every recipient once.
                User.open_task_reminders,
                User.reply_wait,
            ).where(User.id.in_(user_ids))
        )
        return {
            user_id: Prefs(
                policy=machine.policy_for(
                    quiet_hours_enabled=enabled,
                    quiet_start_hour=start,
                    quiet_end_hour=end,
                    open_tasks=open_tasks,
                    reply_wait=reply_wait,
                ),
                notify_obligations=notify,
                announce_enabled=aloud,
                language=language,
            )
            for (
                user_id,
                enabled,
                start,
                end,
                notify,
                aloud,
                language,
                open_tasks,
                reply_wait,
            ) in rows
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

    async def sweep(
        self, *, settings: Settings, now: dt.datetime | None = None
    ) -> tuple[dict[str, int], list[Nudge]]:
        """Move what the passage of time has changed, and say who to tell.

        Deadlines approaching, deadlines gone, nudge caps reached. States and
        schedules are decided here; nothing is delivered here. The caller gets
        a list of `Nudge` and does the sending, outside this transaction —
        which is the same arrangement the reminder sweep uses and for the same
        reason: a slow push vendor must not hold row locks on obligations that
        requests are waiting to read.

        Quiet hours are applied to the *schedule* rather than to delivery. An
        obligation whose next nudge lands at two in the morning has its nudge
        moved to eight; it is not held in a queue until then. That keeps a
        single meaning for `next_reminder_at` — the moment this will be
        mentioned — rather than two, one of which is a lie by up to seven
        hours.
        """
        now = now or dt.datetime.now(dt.UTC)
        counts = {
            "due_soon": 0,
            "overdue": 0,
            "gave_up": 0,
            "nudged": 0,
            "escalated": 0,
            "triggered": 0,
            "nagged": 0,
        }
        nudges: list[Nudge] = []

        due = await self.service.due(now=now)
        # One query for everybody involved, not one per row. The sweep is the
        # only place in the product that touches an unbounded number of people
        # in a single pass, so it is the one place where resolving preferences
        # lazily would turn a tidy loop into a thousand round trips. Owners and
        # whoever is waiting on them, because an escalation addresses the
        # second group and needs their opt-out too.
        involved = {o.owner_id for o in due} | {w for o in due if (w := waiting_party(o))}
        prefs = await self._prefs_for(involved)

        for obligation in due:
            state = machine.state_of(obligation.state)
            deadline = obligation.deadline_at
            event: machine.Event | None = None
            # This person's quiet window, not the default one. Every other
            # interval in the policy is still the product's to set; the hours
            # somebody does not want to be disturbed in are theirs.
            policy = prefs.get(obligation.owner_id, DEFAULT_PREFS).policy

            # Except how long to wait for a reply, which belongs to whoever
            # is waiting.
            #
            # `reply_wait` is the asker's patience — how long they are
            # willing to go without an answer before anything is said. Read
            # off the owner it would be the opposite: the person being chased
            # would control their own chasing, and could switch it off.
            #
            # Composed onto the owner's policy rather than replacing it,
            # because the quiet window still has to be the owner's — they are
            # the one being woken.
            waiting_on = waiting_party(obligation)
            if waiting_on:
                policy = replace(
                    policy,
                    first_nudge=prefs.get(waiting_on, DEFAULT_PREFS).policy.first_nudge,
                )

            # The one touch the person waiting gets before the deadline.
            #
            # `Policy.assigner_lead` — "the assigner hears once, two hours
            # out" — had been in the policy since the engine was written and
            # was read by nothing. Nothing else told them either, so a
            # promise with a time on it produced three reminders on the
            # promiser's phone and silence on the phone of the person who was
            # owed it.
            #
            # Once, which is what `waiting_lead_at` records. The owner gets
            # three because the work is theirs to do; a third party hearing
            # three times about somebody else's deadline is Tok-Tok nagging
            # on their behalf, which is how both of them end up muting it.
            #
            # Before the event branches below, every one of which ends in
            # `continue` — a row crossing into `due_soon` on this pass is
            # exactly a row whose deadline is near.
            #
            # Only for work that was actually agreed to, which is what
            # `deadline_passed` being available means: you cannot be late for
            # something you never said yes to. An unanswered question with a
            # date on it is a different fact, and the person waiting is
            # already being told that one every fifteen minutes — "Uday has
            # this due soon" on top of "no reply from Uday yet" is the same
            # news twice under two names.
            if (
                waiting_on
                and deadline is not None
                and now < deadline
                and now >= deadline - policy.assigner_lead
                and obligation.waiting_lead_at is None
                and machine.can(state, "deadline_passed")
                and not _asleep(obligation, now=now)
            ):
                obligation.waiting_lead_at = now
                nudges.append(
                    await self._nudge(
                        obligation,
                        reason="deadline_approaching",
                        audience="waiting",
                        now=now,
                        prefs=prefs,
                    )
                )

            # A time trigger firing, checked before the deadline branches
            # because for these two the same instant means something else.
            #
            # `deadline_at` is the trigger's moment as well as the task's due
            # date, deliberately: "remind me at six" is one date and giving it
            # two fields would invite them to disagree. What differs is the
            # *event* — a time-triggered task reaching its moment starts
            # chasing, rather than going quietly overdue.
            #
            # Once, and `state != "nagging"` is what makes it once.
            # `("nagging", "triggered")` exists so a second *place crossing*
            # can restart a chase — leaving the office twice in an evening —
            # but a clock has no second crossing. Its instant stays past for
            # ever, so a nagging task re-triggered on every pass: `apply`
            # reset the nag count each time, the cap was never reached, and
            # the thing chased indefinitely. Found on eight migrated
            # reminders from September that were still being nudged every
            # fifteen minutes.
            is_time = triggers.trigger_of(obligation.trigger) == "time"
            if (
                is_time
                and deadline is not None
                and deadline <= now
                and state != "nagging"
                and machine.can(state, "triggered")
                and not _asleep(obligation, now=now)
            ):
                event = "triggered"
                counts["triggered"] += 1
            elif (
                # Not for a time trigger, whose deadline *is* the moment it
                # speaks. Going "overdue" at that same instant would be the
                # trigger happening twice under two names — and with the
                # guard above, it would claim every nagging row on the next
                # pass and announce it as late.
                not is_time
                and deadline is not None
                and deadline <= now
                and machine.can(state, "deadline_passed")
            ):
                event = "deadline_passed"
                counts["overdue"] += 1
            elif (
                deadline is not None
                and machine.can(state, "deadline_approaching")
                and now >= machine.due_soon_at(deadline, policy)
            ):
                event = "deadline_approaching"
                counts["due_soon"] += 1
            elif (
                # A task with no time and no place, reaching the moment it
                # was told to start asking.
                #
                # Fired as `triggered` rather than given a branch of its own,
                # because what has to happen next is exactly what happens
                # when a doorway or a clock fires: say it once now, then keep
                # asking on the nag interval until it is done or snoozed.
                # Same state, same chime, same spoken line — the only thing
                # that differs is what started it.
                #
                # Reached only for a row the sweep already selected, so the
                # delay has passed by definition: `schedule_for` put
                # `next_reminder_at` at created-plus-the-chosen-delay, and
                # `due` is what has come around.
                deadline is None
                and triggers.trigger_of(obligation.trigger) == "none"
                # Once. `("nagging", "triggered")` exists so a second place
                # crossing can restart a chase; an open task has no second
                # crossing, and re-triggering would reset the nag count on
                # every pass — the bug eight migrated reminders were found
                # in, chased every fifteen minutes for ever.
                and state != "nagging"
                and machine.can(state, "triggered")
                and not _asleep(obligation, now=now)
            ):
                event = "triggered"
                counts["triggered"] += 1
            elif state == "waiting_for_response" and _at_cap(obligation, policy):
                event = "nudge_cap_reached"
                counts["gave_up"] += 1
            elif state == "overdue" and _overdue_at_cap(obligation, policy):
                event = "overdue_cap_reached"
                counts["gave_up"] += 1

            if event is not None:
                moved = await self.service.apply(obligation, event, actor="sweep", now=now)
                # A state change is worth saying out loud: "this is due in an
                # hour" and "this is now late" are the two moments somebody
                # actually needs to hear about, and they are exactly the ones a
                # reminder coming round on schedule is not.
                reason = _REASON_FOR_EVENT.get(event)
                if reason is not None:
                    if event == "triggered":
                        # The trigger says it at once rather than waiting out
                        # the first nag interval, so this is the moment the
                        # thing speaks — and the lifetime counter has to be
                        # bumped here as well as in the nag loop below, or a
                        # reminder that went off exactly once reports never
                        # having gone off at all.
                        moved.fire_count += 1
                        moved.last_nag_at = now
                    nudges.append(
                        await self._nudge(
                            moved, reason=reason, audience="owner", now=now, prefs=prefs
                        )
                    )
                    # And the person waiting, when a deadline has passed with
                    # the work undone.
                    #
                    # Only this event. `deadline_approaching` is handled
                    # above on the asker's own lead, and a trigger firing is
                    # the owner's phone going off about where they are
                    # standing — nobody else's business.
                    #
                    # Once, by construction rather than by a flag: the
                    # machine allows `deadline_passed` from a given state
                    # once, so the row is `overdue` by the next pass and this
                    # branch is unreachable for it. What follows is the
                    # fifteen-minute chase, and that is the owner's.
                    if event == "deadline_passed" and waiting_on:
                        nudges.append(
                            await self._nudge(
                                moved, reason=reason, audience="waiting", now=now, prefs=prefs
                            )
                        )
                elif event in ("nudge_cap_reached", "overdue_cap_reached"):
                    # Given up on. The owner has been told enough times; the
                    # person waiting has not been told at all, and is the one
                    # who can now do something about it.
                    escalation = await self._escalation(moved, now=now, prefs=prefs)
                    if escalation is not None:
                        nudges.append(escalation)
                        counts["escalated"] += 1
                continue

            # The nag loop, which is its own branch because almost nothing
            # about it is shared with the reminders above.
            if state == "nagging":
                if _asleep(obligation, now=now):
                    # Snoozed after the sweep picked it up. Put back to sleep
                    # rather than nagged: the row is re-read on the next pass.
                    obligation.next_reminder_at = obligation.snoozed_until
                    continue

                importance = machine.importance_of(obligation.importance)
                obligation.nag_count += 1
                obligation.last_nag_at = now
                # And the lifetime count, which is a different number: the
                # one above is reset whenever a new chasing episode starts,
                # and "how many times has this thing reminded me" survives
                # that. The reminder surface reports it as `fire_count`.
                obligation.fire_count += 1
                plan = machine.schedule_for(
                    state=state,
                    created_at=obligation.created_at,
                    deadline_at=deadline,
                    reminder_count=obligation.nag_count,
                    now=now,
                    policy=policy,
                    importance=importance,
                    last_nag_at=now,
                )
                # Quiet hours apply to everything except the one category that
                # exists for things that cannot wait until morning. See
                # `ignores_quiet_hours` for why that asymmetry is deliberate.
                obligation.next_reminder_at = (
                    plan.next_reminder_at
                    if machine.ignores_quiet_hours(importance)
                    else _not_in_quiet_hours(
                        plan.next_reminder_at, zone=obligation.timezone, policy=policy
                    )
                )
                counts["nagged"] += 1
                nudges.append(
                    await self._nudge(
                        obligation, reason="nagging", audience="owner", now=now, prefs=prefs
                    )
                )
                continue

            # Nothing changed state: this is a reminder coming round.
            obligation.reminder_count += 1
            plan = machine.schedule_for(
                state=state,
                created_at=obligation.created_at,
                deadline_at=deadline,
                reminder_count=obligation.reminder_count,
                now=now,
                policy=policy,
                # *This* nudge, which is what the next interval is measured
                # from. Left out, both of the repeating schedules below it
                # fall back to a fixed point in the past — `created_at` for a
                # question, the deadline for something overdue — so
                # `next_reminder_at` came back already due and the row was
                # nudged again on the very next pass. Five minutes, the sweep
                # interval, rather than the fifteen the policy says.
                #
                # The column is set below as the stored record of the same
                # fact; this is the copy the schedule is computed from, and
                # assigning it before the call would read as the column being
                # what matters.
                last_nag_at=now,
                answered=obligation.answered_at is not None,
            )
            obligation.next_reminder_at = _not_in_quiet_hours(
                plan.next_reminder_at, zone=obligation.timezone, policy=policy
            )
            counts["nudged"] += 1
            # The last nudge, so the next one is fifteen minutes from now
            # rather than from when the question was asked.
            obligation.last_nag_at = now
            nudges.append(
                await self._nudge(
                    obligation,
                    reason=_REASON_COMING_ROUND.get(state, "deadline_approaching"),
                    audience="owner",
                    now=now,
                    prefs=prefs,
                )
            )

            # And the person waiting, every time rather than once at a cap.
            #
            # They asked, and the thing they asked about has gone unanswered
            # for hours; being told that is the whole value of having asked
            # through something that tracks it. The old shape told them once,
            # after four nudges, as an escalation — so the common case was the
            # asker hearing nothing at all and assuming it had been handled.
            #
            # Two sentences for one fact, which is why `audience` exists: the
            # owner is being asked to reply, the asker is being told there has
            # been no reply. Same row, opposite readings.
            #
            # Only an unanswered question, which is what this sentence is
            # about. It used to run for any state that reached this branch, so
            # the person waiting for an *overdue* task was told "no reply from
            # B yet" every fifteen minutes — about work, not a reply, and for
            # as long as B left it undone. They get one alert when a deadline
            # passes and then nothing; the chase after that is B's.
            if waiting_on and state == "waiting_for_response":
                nudges.append(
                    await self._nudge(
                        obligation,
                        reason="still_waiting",
                        audience="waiting",
                        now=now,
                        prefs=prefs,
                    )
                )

            if plan.escalate:
                escalation = await self._escalation(obligation, now=now, prefs=prefs)
                if escalation is not None:
                    nudges.append(escalation)
                    counts["escalated"] += 1

        await self.db.flush()

        if not settings.obligations_notify:
            # Nothing is delivered. Kept as a log line rather than as an empty
            # list, because what the engine *would* have said is the evidence
            # for turning it on — and because a caller handed nothing has no
            # way to tell "nothing was due" from "delivery is switched off".
            if nudges:
                log.info("obligation.sweep_silent", would_notify=len(nudges), **counts)
            return counts, []

        return counts, nudges

    async def _nudge(
        self,
        obligation: Obligation,
        *,
        reason: str,
        audience: str,
        now: dt.datetime,
        prefs: dict[str, Prefs],
    ) -> Nudge:
        """One thing to say, to one person.

        `audience` decides who hears it and therefore what it means — the
        owner is being asked to act, the person waiting is being told it is
        late. Same row, opposite readings; see `ObligationDuePayload.role`.
        """
        owner_name = await self._display_name(obligation.owner_id)
        assigner_name = (
            await self._display_name(obligation.assigner_id) if obligation.assigner_id else None
        )
        if audience == "owner":
            recipient, counterparty, role = obligation.owner_id, assigner_name, "owner"
        else:
            recipient, counterparty, role = waiting_party(obligation), owner_name, "waiting"

        return Nudge(
            user_id=recipient,
            obligation_id=obligation.id,
            kind=obligation.kind,
            state=obligation.state,
            task=obligation.task,
            deadline_at=obligation.deadline_at,
            deadline_label=_deadline_label(obligation, now=now),
            role=role,
            reason=reason,
            counterparty=counterparty,
            place_label=await self._place_label(obligation.place_id),
            # The recipient's own opt-out, not the owner's. Somebody who has
            # turned obligation nudges off should not start receiving them
            # because a task they assigned went late.
            notify_obligations=prefs.get(recipient, DEFAULT_PREFS).notify_obligations,
            language=prefs.get(recipient, DEFAULT_PREFS).language,
            speak_aloud=prefs.get(recipient, DEFAULT_PREFS).announce_enabled,
            importance=obligation.importance,
        )

    async def _place_label(self, place_id: str | None) -> str | None:
        """What the place a task fires at is called, if it has one.

        One row by primary key, and only for a task that has a place at all —
        which is a small minority — so this is not worth batching into the
        sweep's own query until it is.
        """
        if not place_id:
            return None
        found: str | None = await self.db.scalar(select(Place.label).where(Place.id == place_id))
        return found

    async def done_nudge(
        self, obligation_id: str, *, actor_id: str, now: dt.datetime | None = None
    ) -> Nudge | None:
        """Tell the person waiting that the work is done, or `None` if nobody is.

        The last thing missing from a tracked promise. The product chased B
        before the deadline and told A when it passed, and then B did the
        thing and A found out the next time they opened the app — which for
        the person who was owed something is the one moment that actually
        matters. "No reply from Hari yet" every fifteen minutes and silence
        when he replies is an assistant that only ever brings bad news.

        Only when the owner is the one who said so. `complete` is open to
        either party on purpose — the person waiting often learns it is done
        before the person who did it gets round to saying so — and telling
        them what they themselves just typed is the shape of notification
        that makes people distrust the rest.

        Returns a `Nudge` rather than sending one, for the reason the sweep
        does: the row is committed and the locks are released before any
        network call.
        """
        now = now or dt.datetime.now(dt.UTC)
        obligation = await self.db.get(Obligation, obligation_id)
        if obligation is None or obligation.deleted_at is not None:
            return None
        if actor_id != obligation.owner_id:
            return None
        waiting_on = waiting_party(obligation)
        if not waiting_on:
            # A task somebody set themselves, finished by themselves. There
            # is no second side to tell.
            return None

        prefs = await self._prefs_for({obligation.owner_id, waiting_on})
        return await self._nudge(
            obligation, reason="done", audience="waiting", now=now, prefs=prefs
        )

    async def _escalation(
        self, obligation: Obligation, *, now: dt.datetime, prefs: dict[str, Prefs]
    ) -> Nudge | None:
        """Tell whoever is waiting, once, that this is not happening.

        Once is the whole design. `escalated_at` is the record of it, and a
        row that already carries one is skipped — an escalation that repeated
        would make Tok-Tok a nag about somebody else's work, which is the one
        thing more annoying than nagging about your own.

        Returns None when there is nobody waiting. A promise made unprompted
        has no assigner and nobody to escalate to; the owner has already been
        told as often as the policy allows, and telling them again under a
        different name would be the same nag with a new label.
        """
        if obligation.escalated_at is not None:
            return None
        if not waiting_party(obligation):
            return None

        obligation.escalated_at = now
        return await self._nudge(
            obligation, reason="escalation", audience="waiting", now=now, prefs=prefs
        )

    async def _display_name(self, user_id: str) -> str | None:
        profile = await self.db.scalar(
            select(Profile.display_name).where(Profile.user_id == user_id)
        )
        return profile


# -- small helpers ---------------------------------------------------------


def _asleep(obligation: Obligation, *, now: dt.datetime) -> bool:
    """Whether a snooze is still running on this row.

    The sweep reads rows whose `next_reminder_at` has come around, and a
    snooze moves that — so in the normal case a snoozed row is simply not
    selected. This exists for the case where it is: somebody snoozing between
    the query and the loop, and a row whose `next_reminder_at` was moved by a
    deadline change rather than by the snooze.

    One function so that the trigger path and the nag path cannot disagree
    about it, which is the same reason `is_snoozed` exists in
    `core/task_triggers.py` for the pure side.
    """
    return obligation.snoozed_until is not None and obligation.snoozed_until > now


def _not_in_quiet_hours(
    moment: dt.datetime | None, *, zone: str, policy: machine.Policy
) -> dt.datetime | None:
    """Move a scheduled nudge out of this person's quiet window.

    `defer_past_quiet` is pure and, as its docstring insists, compares hours
    without converting — a quiet-hours rule applied in the wrong timezone is
    worse than none at all. So the conversion happens here, where the zone is
    known: the instant is read in the owner's local time, deferred if it falls
    in the window, and written back as UTC.

    None passes through. A finished obligation, or one with no deadline to
    remind about, has nothing to move.
    """
    if moment is None:
        return None
    try:
        local = moment.astimezone(reminder_rules.resolve_zone(zone))
    except Exception:
        # An unloadable zone must not cost somebody their reminder. Left where
        # it is rather than deferred by a guess.
        log.warning("obligation.unknown_zone", zone=zone)
        return moment
    deferred = machine.defer_past_quiet(local, policy)
    return deferred.astimezone(dt.UTC)


def _deadline_label(obligation: Obligation, *, now: dt.datetime) -> str:
    """The deadline as a person reads it, in their own zone.

    Rendered server-side so every client agrees about what "today" means — the
    same reason `ReminderService.describe_due` exists, and this defers to it
    rather than growing a second opinion about date formatting.
    """
    if obligation.deadline_at is None:
        # Not a failure. A question nobody has answered has no due date at
        # all, and saying so is better than an empty space.
        return obligation.deadline_text or "no deadline"
    return ReminderService.describe_due(obligation.deadline_at, obligation.timezone)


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
    if policy.max_nudges is None:
        # No cap, which is the default. An unanswered question that stops
        # being mentioned is one that quietly stopped mattering, which is the
        # opposite of tracking it — so the asking continues and both parties
        # keep hearing about it until somebody ends it. See `Policy`.
        return False
    return obligation.reminder_count >= policy.max_nudges


def _overdue_at_cap(obligation: Obligation, policy: machine.Policy) -> bool:
    if policy.max_overdue_nudges is None:
        # No cap, which is the default. Going quiet about something late is
        # the product giving up on the one thing it was asked to hold on to —
        # see `Policy.overdue_steps`.
        return False
    return obligation.reminder_count >= policy.max_overdue_nudges


def _is_self(named: str) -> bool:
    """Whether a transcript name is the speaker referring to themselves.

    The list lives with the speaker map, which needs the same question
    answered and knows the Telugu and Hindi words too — a transcript of a
    Telugu meeting says "నేను", and this used to read that as a name nobody
    could resolve.
    """
    return " ".join(named.split()).casefold() in voices_of.SELF_WORDS


def _chase_text(entry: LedgerEntry) -> str:
    """What the task about a debt is called.

    Written here rather than on the device for the reason every other line
    like it is: the phrasing of a direction is the thing that is easy to get
    backwards, and one wrong rendering of "you owe Hari" is a person chasing
    somebody for money they themselves owe.
    """
    shown = money.format_amount(entry.amount_minor, entry.currency)
    who = entry.counterparty_text or "someone"
    if entry.direction == money.OWED_BY_ME:
        return f"Pay {who} {shown}"
    return f"Collect {shown} from {who}"


def _confidence_of(item: dict[str, Any]) -> float:
    """How sure the extraction was about one action item.

    Zero when it did not say, which is the safe direction: a recording read
    before the field existed, or a model that omitted it, produces a
    suggestion rather than a task nobody asked for. Inventing a number here
    would be the one place in this chain where confidence was manufactured
    rather than reported.
    """
    try:
        return float(item.get("confidence") or 0.0)
    except (TypeError, ValueError):
        return 0.0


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

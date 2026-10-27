"""Voice routing.

The pipeline the whole product is named for: a voice note arrives, and a
message comes out the other end addressed to the people the speaker named.

    transcribe -> extract intent -> resolve recipients -> confirm -> deliver

The rule this obeys, above everything else: **nothing is delivered to a
person the speaker did not clearly name.** Every stage that cannot be certain
hands the decision back to the user, and the resolver's per-signal evidence is
written down so a misroute can be explained rather than guessed at.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from toktok.config import Settings
from toktok.core import intent as intent_rules
from toktok.core.errors import NotFoundError, PermissionDeniedError, ValidationError
from toktok.core.ids import new_id
from toktok.core.resolver import Candidate, Resolution, resolve_all
from toktok.db.models import (
    AiRouting,
    AuditLog,
    Contact,
    Conversation,
    ConversationMember,
    Profile,
    User,
)
from toktok.logging import get_logger
from toktok.modules.ai_router.schemas import RoutingCandidateOut, RoutingOut, RoutingTargetOut
from toktok.modules.conversations.service import ConversationService
from toktok.modules.media.rules import ALLOWED_TYPES
from toktok.providers.interfaces import AsrProvider, LlmProvider, Transcript

log = get_logger(__name__)

# How long an auto-sent message can be taken back. Long enough to notice and
# react, short enough that the recipient has probably not replied yet.
UNDO_WINDOW_SECONDS = 5

# A routing nobody confirms is not left hanging forever.
ROUTING_EXPIRY_MINUTES = 30

# A routing utterance is a sentence, not a voice note. The 25 MB attachment
# cap is the wrong shape here: this audio rides on the request itself, and
# anything near a minute of speech fits comfortably under this.
MAX_UTTERANCE_BYTES = 8 * 1024 * 1024

# Names handed to the recogniser as hints. Capped because engines charge
# for — and get worse at — unbounded hint lists.
MAX_PHRASE_HINTS = 200

# How many colleagues a single utterance may pull out of the directory.
# Bounded because a common first name in a large organisation would
# otherwise hand the resolver hundreds of equally weak matches — and a
# chooser with two hundred rows in it is not a choice.
MAX_DIRECTORY_CANDIDATES = 40

# How many colleagues to offer when a spoken name matched nobody. Short
# enough to read at a glance on a phone; the alternative is an empty dialog.
MAX_ROSTER = 12

# Names to look up per utterance. Anything beyond this is a mis-parse that
# swallowed the message, and `intent.MAX_RECIPIENTS` already caps the
# recipients themselves.
MAX_RECIPIENT_NAMES = 8


@dataclass(frozen=True, slots=True)
class RoutingOutcome:
    routing: AiRouting
    resolutions: tuple[Resolution, ...]
    auto_send: bool


class VoiceRoutingService:
    def __init__(self, db: AsyncSession, settings: Settings, llm: LlmProvider) -> None:
        self.db = db
        self.settings = settings
        self.llm = llm
        self.conversations = ConversationService(db)

    # -- candidates -------------------------------------------------------
    async def candidates_for(
        self, user_id: str, spoken: Sequence[str] | None = None
    ) -> list[Candidate]:
        """Everyone and everything this speaker could plausibly mean.

        Three sources, in descending order of how likely they are to be meant:

        1. **Contacts** — carrying an interaction prior, so the person you
           message daily outranks a namesake you have never spoken to.
        2. **Groups** you belong to.
        3. **The directory** — colleagues who are not in your address book,
           looked up by the name that was actually said.

        The third used to be excluded, on the reasoning that routing to a
        stranger was worse than failing. That held while Tok-Tok was an
        address book. It stopped holding when it grew departments, roles and
        an administrator: everyone in the directory is a colleague, and
        refusing to find them meant saying "Dinesh" reached nobody while
        Dinesh sat in the admin dashboard.

        What has *not* changed is the rule that matters: the directory only
        widens who can be *found*, never who is written to without asking. A
        directory match carries no prior, so it never auto-sends on its own
        — it is offered, and a person confirms.

        ``spoken`` is what the resolver is about to look for. Passing it lets
        the directory be queried for those names rather than loaded whole,
        which is the difference between one indexed lookup and dragging the
        entire organisation into memory on every utterance.
        """
        contact_rows = await self.db.execute(
            select(Contact, Profile)
            .join(Profile, Profile.user_id == Contact.contact_user_id)
            .where(Contact.owner_id == user_id)
        )
        contacts = list(contact_rows)

        # Normalise the interaction score into 0..1 against this user's own
        # address book — the resolver ranks within a population it cannot see.
        highest = max((c.interaction_score for c, _ in contacts), default=0.0) or 1.0

        candidates: list[Candidate] = [
            Candidate(
                target_id=contact.contact_user_id,
                target_type="user",
                display_name=profile.display_name,
                full_name=profile.full_name,
                name_variants=tuple(
                    v for v in [contact.nickname, *(profile.name_variants or [])] if v
                ),
                prior=min(1.0, contact.interaction_score / highest),
            )
            for contact, profile in contacts
        ]

        group_rows = await self.db.execute(
            select(Conversation)
            .join(ConversationMember, ConversationMember.conversation_id == Conversation.id)
            .where(
                ConversationMember.user_id == user_id,
                Conversation.type == "group",
            )
        )
        candidates.extend(
            Candidate(
                target_id=conversation.id,
                target_type="group",
                display_name=conversation.title or "",
                prior=0.0,
            )
            for conversation in group_rows.scalars()
            if conversation.title
        )

        if spoken:
            candidates.extend(
                await self._directory_candidates(
                    user_id, spoken, already={c.target_id for c in candidates}
                )
            )
            # Still nothing. Rather than answering "nobody matches that name"
            # and leaving the person with a dialog that asks them to choose
            # from an empty list, offer the colleagues they could plausibly
            # have meant. A name the recogniser mangled past recognition is
            # still a name aimed at somebody, and picking from a short list
            # beats recording the whole thing again.
            if not candidates:
                candidates.extend(await self._roster(user_id))
        return candidates

    async def _roster(self, user_id: str) -> list[Candidate]:
        """Who to offer when the name matched nobody at all.

        Ordered by who was here most recently, which is the best guess
        available once the name itself has told us nothing. Bounded, because
        this is a list to pick from rather than an org chart.

        Every one of these is flagged as coming from the directory, so none
        of them can be sent to without a person choosing them first — the
        same rule that governs any other directory match. A roster that could
        auto-send would be a lottery.
        """
        rows = await self.db.execute(
            select(Profile)
            .join(User, User.id == Profile.user_id)
            .where(User.id != user_id, User.is_active.is_(True))
            .order_by(User.last_seen_at.desc().nullslast(), Profile.display_name)
            .limit(MAX_ROSTER)
        )
        return [
            Candidate(
                target_id=profile.user_id,
                target_type="user",
                display_name=profile.display_name,
                full_name=profile.full_name,
                name_variants=tuple(v for v in (profile.name_variants or []) if v),
                prior=0.0,
                from_directory=True,
            )
            for profile in rows.scalars()
        ]

    async def _directory_candidates(
        self, user_id: str, spoken: Sequence[str], *, already: set[str]
    ) -> list[Candidate]:
        """Colleagues matching the names that were said.

        Filtered in the database rather than in Python. Two predicates,
        because each misses what the other catches:

        - ``ILIKE`` finds a name contained in what was said, which covers
          "Dinesh" against "Dinesh Kumar".
        - Trigram similarity finds names the recogniser heard *nearly* right.
          "Danesh" shares no substring with "Dinesh" but scores well here,
          and the GIN index on ``display_name`` makes it cheap.

        Only a prefilter: the real scoring — phonetics, transliteration,
        nicknames — is the resolver's, and it needs plausible rows rather
        than the right one.
        """
        wanted = [name.strip() for name in spoken if name and name.strip()]
        if not wanted:
            return []

        clauses: list[ColumnElement[bool]] = []
        for name in wanted[:MAX_RECIPIENT_NAMES]:
            clauses.append(Profile.display_name.ilike(f"%{name}%"))
            # `%` is the pg_trgm similarity operator, and the one that uses
            # the index. `.bool_op` keeps SQLAlchemy from reading it as
            # modulo.
            clauses.append(Profile.display_name.bool_op("%")(name))
            # Someone may be stored under a spelling they are not called by.
            clauses.append(Profile.name_variants.contains([name]))

        rows = await self.db.execute(
            select(Profile)
            .join(User, User.id == Profile.user_id)
            .where(
                User.id != user_id,
                # A switched-off account is not a person you can message.
                User.is_active.is_(True),
                or_(*clauses),
            )
            .limit(MAX_DIRECTORY_CANDIDATES)
        )

        return [
            Candidate(
                target_id=profile.user_id,
                target_type="user",
                display_name=profile.display_name,
                full_name=profile.full_name,
                name_variants=tuple(v for v in (profile.name_variants or []) if v),
                # No prior: a colleague you have never messaged should be
                # findable, not assumed.
                prior=0.0,
                from_directory=True,
            )
            for profile in rows.scalars()
            if profile.user_id not in already
        ]

    # -- hearing ----------------------------------------------------------
    async def phrase_hints(self, user_id: str) -> list[str]:
        """Names to bias the recogniser toward.

        This is the single biggest lever on proper-name accuracy in
        code-mixed speech: "Abhilash" is not in any general language model,
        and an engine that has never been told the name will return
        something that merely rhymes with it. Nicknames and stored variants
        go in too, because the speaker may use any of them.
        """
        hints: list[str] = []
        seen: set[str] = set()
        for candidate in await self.candidates_for(user_id):
            for name in (candidate.display_name, *candidate.name_variants):
                cleaned = name.strip()
                key = cleaned.casefold()
                if cleaned and key not in seen:
                    seen.add(key)
                    hints.append(cleaned)
        return hints[:MAX_PHRASE_HINTS]

    async def transcribe(
        self,
        *,
        user_id: str,
        audio: bytes,
        mime_type: str,
        asr: AsrProvider,
        language: str | None = None,
    ) -> Transcript:
        """Turn recorded speech into words.

        Validation happens here rather than at the edge because the size and
        type rules are part of what the pipeline guarantees, not a detail of
        how the bytes arrived.
        """
        if not audio:
            raise ValidationError("No audio arrived. Try recording again.")
        if len(audio) > MAX_UTTERANCE_BYTES:
            raise ValidationError("That recording is too long. Keep it under a minute.")

        base = mime_type.split(";")[0].strip().lower()
        if base not in ALLOWED_TYPES["audio"]:
            raise ValidationError(f"{base or 'That file'} is not an audio format we can read.")

        transcript = await asr.transcribe(
            audio,
            mime_type=base,
            language_hint=language or self.settings.default_language,
            phrase_hints=await self.phrase_hints(user_id),
        )
        log.info(
            "ai_router.transcribed",
            provider=asr.name,
            language=transcript.language,
            confidence=transcript.confidence,
            bytes=len(audio),
        )
        return transcript

    # -- the pipeline -----------------------------------------------------
    async def route(
        self,
        *,
        user_id: str,
        transcript: str,
        language: str | None = None,
        source_attachment_id: str | None = None,
    ) -> RoutingOutcome:
        """Turn a transcript into a pending routing decision."""
        extracted = await self._extract(transcript, language or self.settings.default_language)

        candidates = await self.candidates_for(user_id, extracted.recipients)
        resolutions = tuple(
            resolve_all(
                list(extracted.recipients),
                candidates,
                romanised=list(extracted.recipients_latin) or None,
            )
        )

        # Confident on every name, and at least one name — otherwise a human
        # decides. Partial certainty is not certainty: sending to the one we
        # recognised and silently dropping the other is its own failure.
        auto_send = bool(resolutions) and all(r.decision == "confident" for r in resolutions)

        # ...and never straight to somebody found in the directory. The name
        # may have matched perfectly, but this is a colleague the speaker has
        # never messaged, and a wrong guess reaches a real person at work
        # before anyone sees it. Being found is the new part; being written
        # to unseen is not. Once they reply they are a contact, and the next
        # one sends as usual.
        if any(r.best and r.best.candidate.from_directory for r in resolutions):
            auto_send = False

        if extracted.intent != "send_message" or not extracted.recipients:
            auto_send = False

        # "pending" means every name resolved and this may send on its own.
        # "awaiting_confirmation" means a human has to choose. The distinction
        # is stored rather than recomputed, because /send must be able to
        # refuse a routing that was never fully resolved — otherwise it
        # delivers to the names it recognised and silently drops the rest,
        # and the speaker believes everyone received it.
        status = "pending" if auto_send else "awaiting_confirmation"

        routing = AiRouting(
            id=new_id(),
            user_id=user_id,
            source_attachment_id=source_attachment_id,
            transcript=transcript,
            language=extracted.language,
            intent=extracted.intent,
            # English is what gets stored and sent — one canonical rendering,
            # so every other language is produced from the same text. The
            # spoken words go beside it, not instead of it.
            #
            # `or extracted.message_body` because the rule-based extractor
            # supplies no English rendering: its input was already Latin and
            # there is nothing to convert. Falling back to the spoken form
            # keeps that path working exactly as it did.
            message_body=extracted.message_body_english or extracted.message_body,
            message_body_original=(
                extracted.message_body
                if extracted.message_body_english
                and extracted.message_body
                and extracted.message_body_english != extracted.message_body
                else None
            ),
            candidates=self._evidence(extracted, resolutions),
            chosen_ids=[
                r.best.candidate.target_id
                for r in resolutions
                if r.decision == "confident" and r.best
            ],
            confidence=min((r.best.confidence for r in resolutions if r.best), default=0.0),
            confirmed_by_user=False,
            status=status,
        )
        self.db.add(routing)
        await self.db.flush()

        log.info(
            "ai_router.resolved",
            routing_id=routing.id,
            intent=extracted.intent,
            names=len(extracted.recipients),
            auto_send=auto_send,
            status=status,
        )
        return RoutingOutcome(routing=routing, resolutions=resolutions, auto_send=auto_send)

    async def _extract(self, transcript: str, language: str) -> intent_rules.VoiceIntent:
        """Ask the model, or fall back to the rules.

        The model's output is validated into the same shape the rules produce,
        so nothing downstream knows or cares which one ran.
        """
        if self.llm.name == "stub":
            return intent_rules.extract(transcript, language=language)

        result = await self.llm.extract(
            system=(
                "You route voice messages. Identify who the speaker asked to send "
                "the message to, and separate the message itself from the routing "
                "instruction. Never invent a recipient."
            ),
            prompt=transcript,
            schema=intent_rules.INTENT_SCHEMA,
        )
        data = result.data
        if not isinstance(data.get("recipients"), list):
            # A malformed result is an error, not something to salvage —
            # falling back to the rules is safer than half-trusting it.
            log.warning("ai_router.model_output_rejected", model=result.model)
            return intent_rules.extract(transcript, language=language)

        # Positional, and only trusted when the count matches. A model that
        # returned four names and three spellings would otherwise have its
        # third spelling scored against the fourth name — a misroute built
        # out of two correct answers.
        spoken = tuple(str(name) for name in data["recipients"])
        romanised = data.get("recipients_latin")
        latin: tuple[str, ...] = ()
        if isinstance(romanised, list) and len(romanised) == len(spoken):
            latin = tuple(str(name) for name in romanised)
        elif romanised is not None:
            log.warning(
                "ai_router.transliteration_discarded",
                model=result.model,
                names=len(spoken),
                romanised=len(romanised) if isinstance(romanised, list) else None,
            )

        return intent_rules.VoiceIntent(
            intent="send_message" if data.get("intent") == "send_message" else "unknown",
            recipients=spoken,
            recipients_latin=latin,
            message_body=str(data.get("message_body") or ""),
            message_body_english=str(data.get("message_body_english") or ""),
            language=str(data.get("language") or language),
            reason=f"extracted by {result.model}",
        )

    @staticmethod
    def _evidence(
        extracted: intent_rules.VoiceIntent, resolutions: tuple[Resolution, ...]
    ) -> dict[str, object]:
        """Everything the decision was based on, kept for the audit record.

        The losing candidates matter as much as the winner: without them, a
        misroute can only be guessed at after the fact.
        """
        return {
            "intent_reason": extracted.reason,
            "spoken_names": list(extracted.recipients),
            # Kept beside the spoken form because a misroute traced back to a
            # bad transliteration is otherwise indistinguishable from one
            # traced back to a bad recognition.
            "romanised_names": list(extracted.recipients_latin),
            "resolutions": [
                {
                    "spoken": r.spoken,
                    "decision": r.decision,
                    "reason": r.reason,
                    "ranked": [
                        {
                            "target_id": s.candidate.target_id,
                            "target_type": s.candidate.target_type,
                            "display_name": s.candidate.display_name,
                            "confidence": s.confidence,
                            "signals": s.signals,
                        }
                        for s in r.ranked
                    ],
                }
                for r in resolutions
            ],
        }

    # -- presenting -------------------------------------------------------
    def to_out(self, outcome: RoutingOutcome) -> RoutingOut:
        targets: list[RoutingTargetOut] = []
        for resolution in outcome.resolutions:
            targets.append(
                RoutingTargetOut(
                    spoken=resolution.spoken,
                    decision=resolution.decision,
                    reason=resolution.reason,
                    candidates=[
                        RoutingCandidateOut(
                            target_id=s.candidate.target_id,
                            target_type=s.candidate.target_type,
                            display_name=s.candidate.display_name,
                            # `label`, not `full_name`: a group has no full
                            # name and must not arrive with a blank one.
                            full_name=s.candidate.label,
                            confidence=s.confidence,
                            signals=s.signals,
                        )
                        for s in resolution.ranked
                    ],
                )
            )

        return RoutingOut(
            id=outcome.routing.id,
            transcript=outcome.routing.transcript or "",
            language=outcome.routing.language or self.settings.default_language,
            intent=outcome.routing.intent or "unknown",
            message_body=outcome.routing.message_body or "",
            status=outcome.routing.status,
            targets=targets,
            requires_confirmation=not outcome.auto_send,
            undo_seconds=UNDO_WINDOW_SECONDS if outcome.auto_send else 0,
        )

    # -- acting -----------------------------------------------------------
    async def load(self, routing_id: str, user_id: str) -> AiRouting:
        routing = await self.db.scalar(select(AiRouting).where(AiRouting.id == routing_id))
        if routing is None:
            raise NotFoundError("That routing no longer exists.")
        if routing.user_id != user_id:
            # Somebody else's pending message is none of this caller's
            # business, and must not even be confirmed to exist.
            raise NotFoundError("That routing no longer exists.")
        return routing

    async def confirm_targets(
        self, *, routing_id: str, user_id: str, target_ids: list[str]
    ) -> tuple[AiRouting, list[str]]:
        """Accept the user's choice of recipients.

        The chosen ids are re-checked against the candidate set rather than
        trusted, so a client cannot confirm its way into a conversation the
        speaker has no access to.
        """
        routing = await self.load(routing_id, user_id)
        if routing.status in ("sent", "cancelled"):
            raise ValidationError("That message has already been dealt with.")

        age = dt.datetime.now(dt.UTC) - routing.created_at
        if age > dt.timedelta(minutes=ROUTING_EXPIRY_MINUTES):
            routing.status = "cancelled"
            await self.db.flush()
            raise ValidationError("That message expired. Record it again.")

        # Rebuilt against the same names the routing was resolved from, so a
        # colleague found in the directory is still allowed when the user
        # picks them. Without the names the directory is not consulted at
        # all, and confirming the chooser's own suggestion would be refused.
        spoken = routing.candidates.get("spoken_names") if routing.candidates else None
        allowed = {
            c.target_id
            for c in await self.candidates_for(
                user_id, [str(name) for name in spoken] if isinstance(spoken, list) else None
            )
        }
        chosen = [tid for tid in dict.fromkeys(target_ids) if tid in allowed]
        if not chosen:
            raise PermissionDeniedError("You cannot send to those recipients.")

        routing.chosen_ids = chosen
        routing.confirmed_by_user = True
        await self.db.flush()
        return routing, chosen

    async def cancel(self, *, routing_id: str, user_id: str) -> AiRouting:
        routing = await self.load(routing_id, user_id)
        routing.status = "cancelled"
        await self.db.flush()
        log.info("ai_router.cancelled", routing_id=routing.id)
        return routing

    async def record_delivery(
        self, *, routing: AiRouting, message_ids: list[str], auto_sent: bool
    ) -> None:
        """Write the delivery down, permanently.

        An append-only record of every message this feature sent on someone's
        behalf. It is what makes routing accuracy measurable in production
        rather than anecdotal, and what answers "why did it go there" when
        somebody disputes it.
        """
        routing.status = "sent"
        self.db.add(
            AuditLog(
                id=new_id(),
                actor_id=routing.user_id,
                action="ai_router.delivered",
                target_type="ai_routing",
                target_id=routing.id,
                meta={
                    "transcript": routing.transcript,
                    "language": routing.language,
                    "chosen_ids": list(routing.chosen_ids or []),
                    "message_ids": message_ids,
                    "auto_sent": auto_sent,
                    "confirmed_by_user": routing.confirmed_by_user,
                    "confidence": routing.confidence,
                    "evidence": routing.candidates,
                },
            )
        )
        await self.db.flush()
        log.info(
            "ai_router.delivered",
            routing_id=routing.id,
            messages=len(message_ids),
            auto_sent=auto_sent,
        )

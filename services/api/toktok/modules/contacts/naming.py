"""Turning a name somebody *said* into the person they meant.

The database half of `core/who_was_meant.py`, which holds the rules and no
queries. Everything that has to ask "which Hari?" goes through here — the
obligation engine while reading a recording or a chat, and the obligations
service when somebody taps an answer — so the picker offers exactly the
people the matcher was choosing between.

That was the reason to extract it. The engine built its candidates one way
and a picker built elsewhere would have built them another, and the failure
mode is unusually nasty: a shortlist that does not contain the person the
matcher nearly chose, so the obvious answer is the one answer not on offer.

Deliberately in `modules/contacts` rather than beside the obligations. What
it reads is the address book — profiles, contacts, aliases, who you talk to
— and nothing about tasks. The ledger needs it too, and voice routing has
its own older copy of the same idea in `ai_router/service.py` that should
eventually come here.
"""

from __future__ import annotations

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.core import resolver, who_was_meant
from toktok.core.ids import new_id
from toktok.db.models import Contact, ConversationMember, NamePick, Profile


class PeopleNaming:
    """Who the people around somebody are, as things they might be called."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def known_to(self, user_id: str) -> list[str]:
        """Everybody this person could plausibly be talking about.

        Their contacts *and* everybody they share a conversation with, which
        are not the same set and both belong. A contact added by email may
        never have been messaged — somebody you owe money to is the obvious
        case, and the ledger is exactly where a name needs settling — while a
        group member may never have been added as a contact.

        Taking only conversations, which this did, made the ledger picker
        empty for a freshly added contact: the one person the name could have
        meant was the one person not offered.

        Themselves too, because "Hari will send the deck" said by a Hari is a
        real sentence, and leaving the speaker out of their own shortlist
        makes the one answer they might need unreachable.

        Still a closed set, which is the privacy line this module is built
        on: `POST /contacts` matches an email exactly because a fuzzy search
        over every account lets anybody enumerate the user base. These are
        people you can already see.
        """
        rooms = select(ConversationMember.conversation_id).where(
            ConversationMember.user_id == user_id
        )
        from_rooms = await self.db.scalars(
            select(ConversationMember.user_id)
            .where(ConversationMember.conversation_id.in_(rooms))
            .distinct()
        )
        from_book = await self.db.scalars(
            select(Contact.contact_user_id).where(Contact.owner_id == user_id)
        )
        among = list(dict.fromkeys([*from_rooms, *from_book, user_id]))
        return among

    async def candidates(self, among: list[str], *, asked_by: str) -> list[resolver.Candidate]:
        """These people, as everything the asker could plausibly have said.

        Four surfaces, and the last two are the ones that exist for
        namesakes:

        * `display_name` — their first name, the label.
        * `full_name` — what makes "Hari Prasad" decisive.
        * `Contact.nickname` — what this asker calls them.
        * `Contact.aliases` — the other things this asker might *say*:
          "Hari anna", "Hari from office". For two Haris with no
          distinguishing surname on record, these are the only thing that can
          ever settle it, because the information is not in the shared name.

        Nicknames were not read here at all until now. Voice routing had been
        reading them since it shipped, so the same name resolved differently
        depending on whether it was spoken or typed — a bug that presents as
        "it works when I say it and not when I write it".

        `interaction_score` becomes the prior: who the asker actually talks
        to. Normalised against their own address book, because the resolver
        ranks within a population it cannot see.
        """
        rows = await self.db.execute(
            select(Profile, Contact)
            .outerjoin(
                Contact,
                and_(
                    Contact.contact_user_id == Profile.user_id,
                    Contact.owner_id == asked_by,
                ),
            )
            .where(Profile.user_id.in_(among))
        )
        found = list(rows)
        loudest = max((c.interaction_score for _, c in found if c), default=0.0) or 1.0

        people: list[resolver.Candidate] = []
        for profile, contact in found:
            if not profile.display_name:
                continue
            said_as = list(profile.name_variants or [])
            if contact is not None:
                if contact.nickname:
                    said_as.append(contact.nickname)
                said_as.extend(contact.aliases or [])
            people.append(
                resolver.Candidate(
                    target_id=profile.user_id,
                    target_type="user",
                    display_name=profile.display_name,
                    full_name=profile.full_name,
                    name_variants=tuple(dict.fromkeys(v for v in said_as if v)),
                    prior=min(1.0, contact.interaction_score / loudest) if contact else 0.0,
                )
            )
        return people

    async def nicknames_for(self, *, owner_id: str, people: list[str]) -> dict[str, str]:
        """What this person calls each of these, where they have said.

        For the picker. "Hari Prasad" and "Hari Kumar" are tellable apart on
        paper and often not in somebody's head — the thing that makes the
        answer obvious is usually "Hari anna", which is what they actually
        call one of them. So the chip reads "Hari Prasad (Hari anna)".

        Only the nickname, not the aliases. A nickname is a label and there
        is one; aliases are matching surfaces and there are several, and a
        chip listing four of them would bury the name it is labelling.
        """
        if not people:
            return {}
        rows = await self.db.execute(
            select(Contact.contact_user_id, Contact.nickname).where(
                Contact.owner_id == owner_id,
                Contact.contact_user_id.in_(people),
                Contact.nickname.is_not(None),
            )
        )
        return {user_id: nickname for user_id, nickname in rows if nickname}

    async def remembered(self, *, owner_id: str, said: str) -> str | None:
        """Who this person last said they meant by this name.

        The reason the product asks only once. Null when they have never been
        asked — and also when the account they picked has since been deleted,
        because the pick cascades away with it. Asking again is the right
        behaviour when the answer no longer points at anybody.
        """
        key = who_was_meant.said_key(said)
        if not key:
            return None
        picked: str | None = await self.db.scalar(
            select(NamePick.user_id).where(NamePick.owner_id == owner_id, NamePick.said_key == key)
        )
        return picked

    async def remember(self, *, owner_id: str, said: str, chosen_id: str) -> None:
        """Keep an answer, so the same question is not asked twice.

        Upserted. People change which Hari they mostly mean, and a pick that
        could only be set once would be a wrong guess carrying the authority
        of an answer — correcting it has to be the same single tap that made
        it.
        """
        key = who_was_meant.said_key(said)
        if not key:
            return
        existing = await self.db.scalar(
            select(NamePick).where(NamePick.owner_id == owner_id, NamePick.said_key == key)
        )
        if existing is not None:
            existing.user_id = chosen_id
            return
        self.db.add(NamePick(id=new_id(), owner_id=owner_id, said_key=key, user_id=chosen_id))
        await self.db.flush()

    async def settle(self, said: str, *, among: list[str], asked_by: str) -> who_was_meant.Meant:
        """Who was meant, or why it is still a question.

        One entry point, so the engine reading a recording and the picker
        answering it are looking at the same shortlist built the same way.
        """
        spoken = (said or "").strip()
        if not spoken or not among:
            return who_was_meant.Meant(said=spoken, user_id=None, reason="nobody to match against")
        return who_was_meant.settle(
            spoken,
            await self.candidates(among, asked_by=asked_by),
            remembered=await self.remembered(owner_id=asked_by, said=spoken),
        )

    async def settle_for(self, said: str, *, asked_by: str) -> who_was_meant.Meant:
        """The same question, against everybody this person knows.

        What a picker wants: the engine narrows the pool to a conversation's
        members, and somebody answering "which Hari?" afterwards should not
        be restricted to the room the sentence was said in.
        """
        return await self.settle(said, among=await self.known_to(asked_by), asked_by=asked_by)

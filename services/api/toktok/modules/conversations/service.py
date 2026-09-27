"""Conversations.

The one subtle piece is opening a direct conversation. Two people tapping
each other's name at the same moment must end up in the *same* room, not two
rooms that then diverge. ``direct_key`` plus a unique index makes that a
database guarantee rather than a hopeful SELECT-then-INSERT.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from toktok.core.errors import NotFoundError, PermissionDeniedError, ValidationError
from toktok.core.ids import new_id
from toktok.core.permissions import ConversationRole
from toktok.db.models import Conversation, ConversationMember, Message, Profile, User
from toktok.logging import get_logger
from toktok.modules.assist.service import assist_is_on
from toktok.modules.conversations.schemas import (
    ConversationMemberSummary,
    ConversationSummary,
    MessagePreview,
)

log = get_logger(__name__)


def direct_key_for(a: str, b: str) -> str:
    """Order-independent key for the pair, so (a,b) and (b,a) collide."""
    low, high = sorted((a, b))
    return f"{low}:{high}"


class ConversationService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # -- membership -------------------------------------------------------
    async def set_assist(
        self, *, conversation_id: str, user_id: str, enabled: bool | None
    ) -> Conversation:
        """Turn reading on or off for one conversation.

        Any member may set it, and it applies to everyone in the
        conversation — because the thing being decided is whether these
        *messages* are read, and a per-member setting would mean one
        person's words being read on account of somebody else's preference.
        """
        await self.require_member(conversation_id, user_id)
        conversation = await self.db.get(Conversation, conversation_id)
        if conversation is None:
            raise NotFoundError("That conversation does not exist.")
        conversation.assist_enabled = enabled
        await self.db.flush()
        log.info(
            "conversations.assist_set",
            conversation_id=conversation_id,
            enabled=enabled,
            actor_id=user_id,
        )
        return conversation

    async def require_member(self, conversation_id: str, user_id: str) -> ConversationMember:
        """Load the caller's membership, or refuse.

        Every read and write goes through here. A non-member must not be able
        to tell an existing conversation from one that never existed, so this
        raises the same error either way.
        """
        member = await self.db.scalar(
            select(ConversationMember).where(
                ConversationMember.conversation_id == conversation_id,
                ConversationMember.user_id == user_id,
            )
        )
        if member is None:
            raise NotFoundError("That conversation does not exist.")
        return member

    async def role_in(self, conversation_id: str, user_id: str) -> ConversationRole | None:
        member = await self.db.scalar(
            select(ConversationMember).where(
                ConversationMember.conversation_id == conversation_id,
                ConversationMember.user_id == user_id,
            )
        )
        return ConversationRole(member.role) if member else None

    async def conversation_ids_for(self, user_id: str) -> list[str]:
        """Every room this user belongs to — used to join socket rooms."""
        rows = await self.db.scalars(
            select(ConversationMember.conversation_id).where(ConversationMember.user_id == user_id)
        )
        return list(rows)

    # -- opening ----------------------------------------------------------
    async def open_direct(
        self, user_id: str, other_user_id: str
    ) -> tuple[ConversationSummary, bool]:
        """Return the conversation and whether this call created it."""
        if user_id == other_user_id:
            raise ValidationError("You cannot start a conversation with yourself.")

        other = await self.db.scalar(select(User).where(User.id == other_user_id))
        if other is None or not other.is_active:
            raise NotFoundError("That person does not exist.")

        key = direct_key_for(user_id, other_user_id)

        existing = await self.db.scalar(select(Conversation).where(Conversation.direct_key == key))
        if existing is not None:
            return await self.summary(existing.id, user_id), False

        conversation_id = new_id()
        # ON CONFLICT DO NOTHING rather than a bare INSERT: if the other person
        # opened the same conversation a millisecond ago, we want their row,
        # not an integrity error surfaced to the user.
        await self.db.execute(
            pg_insert(Conversation)
            .values(
                id=conversation_id,
                type="direct",
                direct_key=key,
                created_by_id=user_id,
                last_seq=0,
            )
            .on_conflict_do_nothing(index_elements=["direct_key"])
        )

        winner = await self.db.scalar(select(Conversation).where(Conversation.direct_key == key))
        if winner is None:  # pragma: no cover - the insert above guarantees a row
            raise NotFoundError("That conversation could not be opened.")

        if winner.id == conversation_id:
            await self.db.execute(
                pg_insert(ConversationMember)
                .values(
                    [
                        {
                            "conversation_id": conversation_id,
                            "user_id": user_id,
                            "role": "member",
                            "joined_at": func.now(),
                        },
                        {
                            "conversation_id": conversation_id,
                            "user_id": other_user_id,
                            "role": "member",
                            "joined_at": func.now(),
                        },
                    ]
                )
                .on_conflict_do_nothing()
            )
            log.info("conversations.opened", conversation_id=conversation_id, type="direct")

        await self.db.flush()
        created = winner.id == conversation_id
        return await self.summary(winner.id, user_id), created

    # -- reading ----------------------------------------------------------
    async def list_for(self, user_id: str) -> list[ConversationSummary]:
        memberships = await self.db.scalars(
            select(ConversationMember)
            .where(ConversationMember.user_id == user_id)
            .options(selectinload(ConversationMember.conversation))
        )
        ordered = sorted(
            memberships,
            # Newest activity first; a conversation with no messages yet sorts
            # by its creation instead of vanishing to the bottom.
            key=lambda m: m.conversation.last_message_at or m.conversation.created_at,
            reverse=True,
        )
        return [await self.summary(m.conversation_id, user_id) for m in ordered]

    async def summary(self, conversation_id: str, viewer_id: str) -> ConversationSummary:
        member = await self.require_member(conversation_id, viewer_id)

        conversation = await self.db.scalar(
            select(Conversation).where(Conversation.id == conversation_id)
        )
        if conversation is None:  # pragma: no cover - membership implies existence
            raise NotFoundError("That conversation does not exist.")

        rows = await self.db.execute(
            select(ConversationMember, Profile)
            .join(Profile, Profile.user_id == ConversationMember.user_id)
            .where(ConversationMember.conversation_id == conversation_id)
        )
        members = [
            ConversationMemberSummary(
                user_id=cm.user_id,
                display_name=profile.display_name,
                avatar_url=profile.avatar_url,
                role=cm.role,
                last_read_seq=cm.last_read_seq,
            )
            for cm, profile in rows
        ]

        last_message = await self.db.scalar(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.seq.desc())
            .limit(1)
        )

        # A direct conversation has no title of its own; it is named after the
        # other person, which differs per viewer.
        title = conversation.title
        avatar_url = conversation.avatar_url
        if conversation.type == "direct":
            other = next((m for m in members if m.user_id != viewer_id), None)
            if other is not None:
                title = other.display_name
                avatar_url = other.avatar_url

        return ConversationSummary(
            id=conversation.id,
            type=conversation.type,
            title=title,
            avatar_url=avatar_url,
            last_seq=conversation.last_seq,
            last_message_at=conversation.last_message_at,
            last_message=(
                MessagePreview(
                    id=last_message.id,
                    seq=last_message.seq,
                    sender_id=last_message.sender_id,
                    type=last_message.type,
                    body=last_message.body,
                    created_at=last_message.created_at,
                    deleted_at=last_message.deleted_at,
                )
                if last_message is not None
                else None
            ),
            members=members,
            unread_count=max(0, conversation.last_seq - member.last_read_seq),
            muted_until=member.muted_until,
            assist_enabled=assist_is_on(conversation),
            archived=member.archived,
        )

    # -- read receipts ----------------------------------------------------
    async def mark_read(self, conversation_id: str, user_id: str, last_read_seq: int) -> int:
        """Advance the read watermark. Never moves backwards.

        A client catching up out of order, or an old event arriving late, must
        not un-read messages.
        """
        member = await self.require_member(conversation_id, user_id)
        conversation = await self.db.scalar(
            select(Conversation).where(Conversation.id == conversation_id)
        )
        ceiling = conversation.last_seq if conversation else last_read_seq
        target = min(max(last_read_seq, member.last_read_seq), ceiling)

        member.last_read_seq = target
        if member.last_delivered_seq < target:
            member.last_delivered_seq = target
        await self.db.flush()
        return target

    async def mark_delivered(self, conversation_id: str, user_id: str, seq: int) -> int:
        member = await self.require_member(conversation_id, user_id)
        if seq > member.last_delivered_seq:
            member.last_delivered_seq = seq
            await self.db.flush()
        return member.last_delivered_seq

    async def require_can_post(self, conversation_id: str, user_id: str) -> ConversationMember:
        member = await self.require_member(conversation_id, user_id)
        if member.archived:
            # Archiving is per-member and does not stop the conversation; it
            # just hides it. Posting un-archives rather than failing.
            member.archived = False
        return member

    async def set_archived(self, conversation_id: str, user_id: str, archived: bool) -> None:
        member = await self.require_member(conversation_id, user_id)
        member.archived = archived
        await self.db.flush()

    @staticmethod
    def ensure_member_or_forbidden(member: ConversationMember | None) -> ConversationMember:
        if member is None:
            raise PermissionDeniedError("You are not in that conversation.")
        return member

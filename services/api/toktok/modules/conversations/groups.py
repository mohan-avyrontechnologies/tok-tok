"""Group conversations.

Separate from ``service.py`` because groups carry all the authority rules —
who may rename, who may remove whom, what happens when the owner walks away —
and mixing that into the code that also serves direct chats makes both harder
to follow.

Every mutation that changes the group writes a system message, so the
conversation itself records its own history rather than silently reshaping.
"""

from __future__ import annotations

import datetime as dt
import secrets

from sqlalchemy import delete as sa_delete
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.core.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from toktok.core.ids import new_id
from toktok.core.permissions import (
    ConversationRole,
    can_add_members,
    can_change_role,
    can_create_invite,
    can_delete_conversation,
    can_remove_member,
    can_rename_conversation,
    can_transfer_ownership,
)
from toktok.db.models import Conversation, ConversationInvite, ConversationMember, Message, User
from toktok.logging import get_logger
from toktok.modules.conversations.schemas import ConversationSummary
from toktok.modules.conversations.service import ConversationService
from toktok.modules.conversations.system_events import SystemEvent, payload

log = get_logger(__name__)

# Large enough that a group cannot be raided by brute-forcing invite codes,
# small enough to paste into a message.
INVITE_CODE_BYTES = 24
MAX_GROUP_MEMBERS = 256
MAX_TITLE_LENGTH = 160


class GroupService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.conversations = ConversationService(db)

    # -- creation ---------------------------------------------------------
    async def create(
        self, *, creator_id: str, title: str, member_ids: list[str]
    ) -> tuple[ConversationSummary, list[str]]:
        """Create a group. Returns the summary and every member's id."""
        cleaned = title.strip()
        if not cleaned:
            raise ValidationError("A group needs a name.")
        if len(cleaned) > MAX_TITLE_LENGTH:
            raise ValidationError(f"Group names are limited to {MAX_TITLE_LENGTH} characters.")

        # Deduplicate and drop the creator if they listed themselves.
        invited = [uid for uid in dict.fromkeys(member_ids) if uid != creator_id]
        if len(invited) + 1 > MAX_GROUP_MEMBERS:
            raise ValidationError(f"A group can hold at most {MAX_GROUP_MEMBERS} people.")

        await self._require_real_users(invited)

        conversation_id = new_id()
        self.db.add(
            Conversation(
                id=conversation_id,
                type="group",
                title=cleaned,
                created_by_id=creator_id,
                last_seq=0,
            )
        )
        await self.db.flush()

        rows = [
            {
                "conversation_id": conversation_id,
                "user_id": creator_id,
                "role": ConversationRole.OWNER.value,
                "joined_at": func.now(),
            },
            *[
                {
                    "conversation_id": conversation_id,
                    "user_id": uid,
                    "role": ConversationRole.MEMBER.value,
                    "joined_at": func.now(),
                }
                for uid in invited
            ],
        ]
        await self.db.execute(pg_insert(ConversationMember).values(rows).on_conflict_do_nothing())

        await self._system_message(
            conversation_id,
            payload(SystemEvent.GROUP_CREATED, actor_id=creator_id, title=cleaned),
        )
        if invited:
            await self._system_message(
                conversation_id,
                payload(SystemEvent.MEMBERS_ADDED, actor_id=creator_id, target_ids=invited),
            )

        await self.db.flush()
        log.info("groups.created", conversation_id=conversation_id, members=len(invited) + 1)
        summary = await self.conversations.summary(conversation_id, creator_id)
        return summary, [creator_id, *invited]

    # -- editing ----------------------------------------------------------
    async def rename(
        self, *, conversation_id: str, actor_id: str, title: str
    ) -> ConversationSummary:
        conversation = await self._require_group(conversation_id, actor_id)
        role = await self.conversations.role_in(conversation_id, actor_id)
        if not can_rename_conversation(role):
            raise PermissionDeniedError("Only admins can rename this group.")

        cleaned = title.strip()
        if not cleaned:
            raise ValidationError("A group needs a name.")
        if len(cleaned) > MAX_TITLE_LENGTH:
            raise ValidationError(f"Group names are limited to {MAX_TITLE_LENGTH} characters.")

        previous = conversation.title
        conversation.title = cleaned
        await self._system_message(
            conversation_id,
            payload(
                SystemEvent.TITLE_CHANGED,
                actor_id=actor_id,
                title=cleaned,
                previous_title=previous,
            ),
        )
        await self.db.flush()
        return await self.conversations.summary(conversation_id, actor_id)

    # -- membership -------------------------------------------------------
    async def add_members(
        self, *, conversation_id: str, actor_id: str, member_ids: list[str]
    ) -> tuple[ConversationSummary, list[str]]:
        await self._require_group(conversation_id, actor_id)
        role = await self.conversations.role_in(conversation_id, actor_id)
        if not can_add_members(role):
            raise PermissionDeniedError("Only admins can add people to this group.")

        existing = set(await self._member_ids(conversation_id))
        to_add = [uid for uid in dict.fromkeys(member_ids) if uid not in existing]
        if not to_add:
            return await self.conversations.summary(conversation_id, actor_id), []

        if len(existing) + len(to_add) > MAX_GROUP_MEMBERS:
            raise ValidationError(f"A group can hold at most {MAX_GROUP_MEMBERS} people.")

        await self._require_real_users(to_add)

        await self.db.execute(
            pg_insert(ConversationMember)
            .values(
                [
                    {
                        "conversation_id": conversation_id,
                        "user_id": uid,
                        "role": ConversationRole.MEMBER.value,
                        "joined_at": func.now(),
                    }
                    for uid in to_add
                ]
            )
            .on_conflict_do_nothing()
        )
        await self._system_message(
            conversation_id,
            payload(SystemEvent.MEMBERS_ADDED, actor_id=actor_id, target_ids=to_add),
        )
        await self.db.flush()

        log.info("groups.members_added", conversation_id=conversation_id, count=len(to_add))
        return await self.conversations.summary(conversation_id, actor_id), to_add

    async def remove_member(
        self, *, conversation_id: str, actor_id: str, target_id: str
    ) -> list[str]:
        """Remove someone, or leave. Returns everyone still in the group."""
        await self._require_group(conversation_id, actor_id)
        actor_role = await self.conversations.role_in(conversation_id, actor_id)
        target_role = await self.conversations.role_in(conversation_id, target_id)
        is_self = actor_id == target_id

        if target_role is None:
            raise NotFoundError("That person is not in this group.")

        if not can_remove_member(actor_role=actor_role, target_role=target_role, is_self=is_self):
            raise PermissionDeniedError(
                "You cannot remove someone at your own level or above."
                if actor_role is not None
                else "You are not in this group."
            )

        await self.db.execute(
            sa_delete(ConversationMember).where(
                ConversationMember.conversation_id == conversation_id,
                ConversationMember.user_id == target_id,
            )
        )

        await self._system_message(
            conversation_id,
            payload(
                SystemEvent.MEMBER_LEFT if is_self else SystemEvent.MEMBER_REMOVED,
                actor_id=actor_id,
                target_ids=[target_id],
            ),
        )

        # The owner walking away must not leave a group nobody can manage.
        if target_role is ConversationRole.OWNER:
            await self._pass_ownership(conversation_id)

        await self.db.flush()
        log.info("groups.member_removed", conversation_id=conversation_id, left=is_self)
        return await self._member_ids(conversation_id)

    async def change_role(
        self, *, conversation_id: str, actor_id: str, target_id: str, new_role: ConversationRole
    ) -> ConversationSummary:
        await self._require_group(conversation_id, actor_id)
        actor_role = await self.conversations.role_in(conversation_id, actor_id)

        if not can_change_role(
            actor_role=actor_role,
            target_is_self=actor_id == target_id,
            new_role=new_role,
        ):
            raise PermissionDeniedError("Only the group owner can change roles.")

        member = await self.db.scalar(
            select(ConversationMember).where(
                ConversationMember.conversation_id == conversation_id,
                ConversationMember.user_id == target_id,
            )
        )
        if member is None:
            raise NotFoundError("That person is not in this group.")

        member.role = new_role.value
        await self._system_message(
            conversation_id,
            payload(
                SystemEvent.ROLE_CHANGED,
                actor_id=actor_id,
                target_ids=[target_id],
                role=new_role.value,
            ),
        )
        await self.db.flush()
        return await self.conversations.summary(conversation_id, actor_id)

    async def transfer_ownership(
        self, *, conversation_id: str, actor_id: str, target_id: str
    ) -> ConversationSummary:
        await self._require_group(conversation_id, actor_id)
        actor_role = await self.conversations.role_in(conversation_id, actor_id)
        if not can_transfer_ownership(actor_role):
            raise PermissionDeniedError("Only the group owner can hand over ownership.")
        if actor_id == target_id:
            raise ValidationError("You already own this group.")

        target = await self.db.scalar(
            select(ConversationMember).where(
                ConversationMember.conversation_id == conversation_id,
                ConversationMember.user_id == target_id,
            )
        )
        if target is None:
            raise NotFoundError("That person is not in this group.")

        # Demote first: a group must never have two owners, even briefly.
        await self.db.execute(
            update(ConversationMember)
            .where(
                ConversationMember.conversation_id == conversation_id,
                ConversationMember.user_id == actor_id,
            )
            .values(role=ConversationRole.ADMIN.value)
        )
        target.role = ConversationRole.OWNER.value

        await self._system_message(
            conversation_id,
            payload(
                SystemEvent.OWNERSHIP_TRANSFERRED,
                actor_id=actor_id,
                target_ids=[target_id],
            ),
        )
        await self.db.flush()
        return await self.conversations.summary(conversation_id, actor_id)

    async def delete(self, *, conversation_id: str, actor_id: str) -> list[str]:
        await self._require_group(conversation_id, actor_id)
        role = await self.conversations.role_in(conversation_id, actor_id)
        if not can_delete_conversation(role):
            raise PermissionDeniedError("Only the group owner can delete this group.")

        members = await self._member_ids(conversation_id)
        await self.db.execute(sa_delete(Conversation).where(Conversation.id == conversation_id))
        await self.db.flush()
        log.info("groups.deleted", conversation_id=conversation_id)
        return members

    # -- mute -------------------------------------------------------------
    async def set_muted(
        self, *, conversation_id: str, user_id: str, until: dt.datetime | None
    ) -> ConversationSummary:
        member = await self.conversations.require_member(conversation_id, user_id)
        if until is not None and until <= dt.datetime.now(dt.UTC):
            raise ValidationError("Choose a time in the future.")
        # Muting is per-member: it silences notifications for you, and nobody
        # else in the group can tell.
        member.muted_until = until
        await self.db.flush()
        return await self.conversations.summary(conversation_id, user_id)

    # -- invites ----------------------------------------------------------
    async def create_invite(
        self,
        *,
        conversation_id: str,
        actor_id: str,
        expires_in_hours: int | None,
        max_uses: int | None,
    ) -> ConversationInvite:
        await self._require_group(conversation_id, actor_id)
        role = await self.conversations.role_in(conversation_id, actor_id)
        if not can_create_invite(role):
            raise PermissionDeniedError("Only admins can create invite links.")

        expires_at = (
            dt.datetime.now(dt.UTC) + dt.timedelta(hours=expires_in_hours)
            if expires_in_hours
            else None
        )
        invite = ConversationInvite(
            id=new_id(),
            conversation_id=conversation_id,
            code=secrets.token_urlsafe(INVITE_CODE_BYTES),
            created_by_id=actor_id,
            expires_at=expires_at,
            max_uses=max_uses,
            uses=0,
        )
        self.db.add(invite)
        await self.db.flush()
        log.info("groups.invite_created", conversation_id=conversation_id)
        return invite

    async def revoke_invite(self, *, invite_id: str, actor_id: str) -> None:
        invite = await self.db.scalar(
            select(ConversationInvite).where(ConversationInvite.id == invite_id)
        )
        if invite is None:
            raise NotFoundError("That invite does not exist.")

        await self._require_group(invite.conversation_id, actor_id)
        role = await self.conversations.role_in(invite.conversation_id, actor_id)
        if not can_create_invite(role):
            raise PermissionDeniedError("Only admins can revoke invite links.")

        invite.revoked_at = dt.datetime.now(dt.UTC)
        await self.db.flush()

    async def join_by_invite(
        self, *, code: str, user_id: str
    ) -> tuple[ConversationSummary, list[str], bool]:
        """Join via a link. Returns the group, its members, and whether this
        call actually added the caller."""
        invite = await self.db.scalar(
            select(ConversationInvite).where(ConversationInvite.code == code)
        )
        # One message for every failure mode. Distinguishing "no such code"
        # from "expired" would confirm to a stranger that a group exists.
        invalid = ValidationError("That invite link is not valid any more.")
        if invite is None or invite.revoked_at is not None:
            raise invalid
        if invite.expires_at is not None and invite.expires_at <= dt.datetime.now(dt.UTC):
            raise invalid
        if invite.max_uses is not None and invite.uses >= invite.max_uses:
            raise invalid

        conversation = await self.db.scalar(
            select(Conversation).where(Conversation.id == invite.conversation_id)
        )
        if conversation is None:
            raise invalid

        already = await self.conversations.role_in(conversation.id, user_id)
        if already is not None:
            # Not an error: following your own group's link should just open it.
            return await self.conversations.summary(conversation.id, user_id), [], False

        members = await self._member_ids(conversation.id)
        if len(members) >= MAX_GROUP_MEMBERS:
            raise ConflictError("That group is full.")

        self.db.add(
            ConversationMember(
                conversation_id=conversation.id,
                user_id=user_id,
                role=ConversationRole.MEMBER.value,
                joined_at=dt.datetime.now(dt.UTC),
            )
        )
        invite.uses += 1

        await self._system_message(
            conversation.id,
            payload(
                SystemEvent.MEMBER_JOINED_VIA_INVITE,
                actor_id=user_id,
                target_ids=[user_id],
            ),
        )
        await self.db.flush()
        log.info("groups.joined_via_invite", conversation_id=conversation.id)
        return (
            await self.conversations.summary(conversation.id, user_id),
            [*members, user_id],
            True,
        )

    # -- internals --------------------------------------------------------
    async def _require_group(self, conversation_id: str, actor_id: str) -> Conversation:
        await self.conversations.require_member(conversation_id, actor_id)
        conversation = await self.db.scalar(
            select(Conversation).where(Conversation.id == conversation_id)
        )
        if conversation is None:  # pragma: no cover - membership implies existence
            raise NotFoundError("That conversation does not exist.")
        if conversation.type != "group":
            raise ValidationError("That is not a group conversation.")
        return conversation

    async def _member_ids(self, conversation_id: str) -> list[str]:
        rows = await self.db.scalars(
            select(ConversationMember.user_id).where(
                ConversationMember.conversation_id == conversation_id
            )
        )
        return list(rows)

    async def _require_real_users(self, user_ids: list[str]) -> None:
        if not user_ids:
            return
        found = set(
            await self.db.scalars(
                select(User.id).where(User.id.in_(user_ids), User.is_active.is_(True))
            )
        )
        missing = [uid for uid in user_ids if uid not in found]
        if missing:
            raise NotFoundError("One of those people does not exist.")

    async def _pass_ownership(self, conversation_id: str) -> None:
        """Promote the longest-standing admin, else the longest-standing member."""
        remaining = list(
            await self.db.scalars(
                select(ConversationMember)
                .where(ConversationMember.conversation_id == conversation_id)
                .order_by(ConversationMember.joined_at.asc())
            )
        )
        if not remaining:
            return

        successor = next(
            (m for m in remaining if m.role == ConversationRole.ADMIN.value),
            remaining[0],
        )
        successor.role = ConversationRole.OWNER.value
        await self._system_message(
            conversation_id,
            # No actor: nobody chose this, the group needed an owner.
            payload(SystemEvent.OWNERSHIP_TRANSFERRED, target_ids=[successor.user_id]),
        )
        log.info("groups.ownership_passed", conversation_id=conversation_id)

    async def _system_message(self, conversation_id: str, meta: dict[str, object]) -> Message:
        """Record an event in the timeline.

        Takes a sequence number like any other message so it lands in the
        right place in the thread and reaches clients through the same path.
        """
        seq = await self.db.scalar(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(last_seq=Conversation.last_seq + 1, last_message_at=func.now())
            .returning(Conversation.last_seq)
        )
        message = Message(
            id=new_id(),
            conversation_id=conversation_id,
            sender_id=None,
            seq=int(seq or 0),
            type="system",
            body=None,
            meta=meta,
        )
        self.db.add(message)
        await self.db.flush()
        return message

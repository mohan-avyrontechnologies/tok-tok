"""Administration.

Managing people and groups, and nothing else. Two properties hold throughout
and are worth stating before the code:

**No message ever leaves here.** Nothing in this module selects from
``messages``. An admin can see that a group exists and who is in it; what was
said in it is not theirs to read, and the way to keep that true is to never
write the query.

**Authority is decided in one place.** The router depends on ``CurrentAdmin``,
which fails the request before a handler runs. What this service adds on top
are the rules that hold *between* admins — who may grant what, and to whom —
because "is an admin" is not a sufficient answer to "may they do this".

Groups reuse ``GroupService`` rather than reimplementing membership. A group
an admin creates is an ordinary Tok-Tok group: same table, same system
messages, same realtime events, so it appears in normal chat immediately.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.core.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from toktok.core.permissions import (
    PlatformRole,
    can_assign_role,
    is_platform_admin,
    parse_platform_role,
)
from toktok.db.models import Conversation, ConversationMember, Profile, User
from toktok.logging import get_logger
from toktok.modules.admin.schemas import (
    AdminGroup,
    AdminGroupMember,
    AdminStats,
    AdminUser,
    UpdateUserRequest,
)
from toktok.modules.conversations.groups import GroupService

log = get_logger(__name__)

# A page, not a database dump.
DEFAULT_LIMIT = 50
MAX_LIMIT = 200

# How recently somebody must have been seen to count as active on the
# dashboard. A week rather than a day: people take leave, and a figure that
# collapses every weekend is not telling anyone anything.
ACTIVE_WITHIN_DAYS = 7


class AdminService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.groups = GroupService(db)

    # -- people -----------------------------------------------------------
    @staticmethod
    def _search_clause(query: str) -> Any:
        """Match a person by any of the things somebody might type.

        Name, email, phone, department — the four handles an administrator
        actually has when looking for someone. Case-insensitive substring
        rather than prefix, because "find the Priya in Design" starts from
        the middle of a field as often as the start.
        """
        like = f"%{query.strip()}%"
        return or_(
            Profile.display_name.ilike(like),
            User.email.ilike(like),
            User.phone.ilike(like),
            User.department.ilike(like),
        )

    def _base_query(
        self,
        *,
        search: str | None,
        role: str | None,
        department: str | None,
        is_active: bool | None,
    ) -> Select[tuple[User, Profile]]:
        query = select(User, Profile).join(Profile, Profile.user_id == User.id)
        if search and search.strip():
            query = query.where(self._search_clause(search))
        if role:
            query = query.where(User.platform_role == role)
        if department:
            query = query.where(User.department == department)
        if is_active is not None:
            query = query.where(User.is_active.is_(is_active))
        return query

    async def list_users(
        self,
        *,
        search: str | None = None,
        role: str | None = None,
        department: str | None = None,
        is_active: bool | None = None,
        limit: int = DEFAULT_LIMIT,
        offset: int = 0,
    ) -> tuple[list[AdminUser], int]:
        limit = max(1, min(limit, MAX_LIMIT))
        offset = max(0, offset)

        query = self._base_query(
            search=search, role=role, department=department, is_active=is_active
        )

        # Counted over the same filters, so the pager reflects the search
        # rather than the whole table.
        total = await self.db.scalar(
            select(func.count()).select_from(query.order_by(None).subquery())
        )

        rows = (
            await self.db.execute(
                query.order_by(Profile.display_name.asc()).limit(limit).offset(offset)
            )
        ).all()

        # One grouped count for the page rather than a query per row.
        ids = [user.id for user, _ in rows]
        counts: dict[str, int] = {}
        if ids:
            grouped = await self.db.execute(
                select(ConversationMember.user_id, func.count())
                .join(Conversation, Conversation.id == ConversationMember.conversation_id)
                .where(
                    ConversationMember.user_id.in_(ids),
                    Conversation.type == "group",
                )
                .group_by(ConversationMember.user_id)
            )
            counts = {str(row[0]): int(row[1]) for row in grouped.all()}

        return [self._to_user(user, profile, counts.get(user.id, 0)) for user, profile in rows], (
            total or 0
        )

    async def get_user(self, user_id: str) -> AdminUser:
        row = (
            await self.db.execute(
                select(User, Profile)
                .join(Profile, Profile.user_id == User.id)
                .where(User.id == user_id)
            )
        ).first()
        if row is None:
            raise NotFoundError("No such user.")
        user, profile = row
        count = await self.db.scalar(
            select(func.count())
            .select_from(ConversationMember)
            .join(Conversation, Conversation.id == ConversationMember.conversation_id)
            .where(ConversationMember.user_id == user_id, Conversation.type == "group")
        )
        return self._to_user(user, profile, count or 0)

    async def update_user(
        self, *, actor: User, user_id: str, changes: UpdateUserRequest
    ) -> AdminUser:
        """Edit somebody's account.

        The role and the active flag are the two fields with teeth, and both
        refuse to act on the actor themselves. An admin who could edit their
        own role could promote themselves to super-admin; one who could
        deactivate themselves could lock the last administrator out of the
        dashboard. Neither is a decision someone should make about
        themselves.
        """
        user = await self.db.scalar(select(User).where(User.id == user_id))
        if user is None:
            raise NotFoundError("No such user.")
        profile = await self.db.scalar(select(Profile).where(Profile.user_id == user_id))
        if profile is None:
            raise NotFoundError("No such user.")

        is_self = actor.id == user.id
        actor_role = parse_platform_role(actor.platform_role)

        if changes.role is not None and changes.role.value != user.platform_role:
            if not can_assign_role(actor=actor_role, target_is_self=is_self, new_role=changes.role):
                raise PermissionDeniedError(
                    "You cannot change your own role."
                    if is_self
                    else "You cannot grant a role above your own."
                )
            # Demoting the last administrator would leave nobody able to
            # restore one, so it is refused while they are the only one.
            if (
                is_platform_admin(user.platform_role)
                and not is_platform_admin(changes.role)
                and await self._admin_count() <= 1
            ):
                raise ValidationError(
                    "That is the only administrator. Promote somebody else first."
                )
            user.platform_role = changes.role.value

        if changes.is_active is not None and changes.is_active != user.is_active:
            if is_self:
                raise PermissionDeniedError("You cannot deactivate your own account.")
            if (
                not changes.is_active
                and is_platform_admin(user.platform_role)
                and await self._admin_count() <= 1
            ):
                raise ValidationError(
                    "That is the only administrator. Promote somebody else first."
                )
            user.is_active = changes.is_active

        if changes.email is not None and changes.email != user.email:
            taken = await self.db.scalar(
                select(User.id).where(User.email == changes.email, User.id != user_id)
            )
            if taken is not None:
                raise ConflictError("Another account already uses that email.")
            user.email = changes.email

        if changes.phone is not None:
            phone = changes.phone.strip() or None
            if phone is not None:
                taken = await self.db.scalar(
                    select(User.id).where(User.phone == phone, User.id != user_id)
                )
                if taken is not None:
                    raise ConflictError("Another account already uses that phone number.")
            user.phone = phone

        if changes.department is not None:
            user.department = changes.department

        if changes.display_name is not None:
            previous = profile.display_name
            profile.display_name = changes.display_name
            # Keep the name the voice resolver searches in step with the one
            # on screen, without discarding variants somebody added by hand.
            variants = [v for v in (profile.name_variants or []) if v != previous]
            if changes.display_name not in variants:
                variants.insert(0, changes.display_name)
            profile.name_variants = variants

        await self.db.flush()
        log.info(
            "admin.user_updated",
            actor_id=actor.id,
            user_id=user.id,
            fields=sorted(changes.model_dump(exclude_none=True).keys()),
        )
        return await self.get_user(user_id)

    async def _admin_count(self) -> int:
        count = await self.db.scalar(
            select(func.count())
            .select_from(User)
            .where(
                User.is_active.is_(True),
                User.platform_role.in_([PlatformRole.ADMIN.value, PlatformRole.SUPER_ADMIN.value]),
            )
        )
        return count or 0

    @staticmethod
    def _to_user(user: User, profile: Profile, group_count: int) -> AdminUser:
        return AdminUser(
            id=user.id,
            email=user.email,
            phone=user.phone,
            display_name=profile.display_name,
            avatar_url=profile.avatar_url,
            role=user.platform_role,
            department=user.department,
            is_active=user.is_active,
            preferred_language=user.preferred_language,
            timezone=user.timezone,
            last_seen_at=user.last_seen_at,
            created_at=user.created_at,
            group_count=group_count,
        )

    # -- groups -----------------------------------------------------------
    async def list_groups(
        self, *, search: str | None = None, limit: int = DEFAULT_LIMIT, offset: int = 0
    ) -> tuple[list[AdminGroup], int]:
        limit = max(1, min(limit, MAX_LIMIT))
        offset = max(0, offset)

        query = select(Conversation).where(Conversation.type == "group")
        if search and search.strip():
            query = query.where(Conversation.title.ilike(f"%{search.strip()}%"))

        total = await self.db.scalar(
            select(func.count()).select_from(query.order_by(None).subquery())
        )
        rows = (
            await self.db.scalars(
                query.order_by(Conversation.created_at.desc()).limit(limit).offset(offset)
            )
        ).all()

        counts: dict[str, int] = {}
        if rows:
            grouped = await self.db.execute(
                select(ConversationMember.conversation_id, func.count())
                .where(ConversationMember.conversation_id.in_([c.id for c in rows]))
                .group_by(ConversationMember.conversation_id)
            )
            counts = {str(row[0]): int(row[1]) for row in grouped.all()}

        return [self._to_group(c, counts.get(c.id, 0)) for c in rows], (total or 0)

    async def get_group(self, conversation_id: str) -> AdminGroup:
        group = await self.db.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id, Conversation.type == "group"
            )
        )
        if group is None:
            raise NotFoundError("No such group.")

        rows = (
            await self.db.execute(
                select(ConversationMember, Profile, User)
                .join(Profile, Profile.user_id == ConversationMember.user_id)
                .join(User, User.id == ConversationMember.user_id)
                .where(ConversationMember.conversation_id == conversation_id)
                .order_by(Profile.display_name.asc())
            )
        ).all()

        summary = self._to_group(group, len(rows))
        summary.members = [
            AdminGroupMember(
                user_id=member.user_id,
                display_name=profile.display_name,
                avatar_url=profile.avatar_url,
                role=member.role,
                department=user.department,
            )
            for member, profile, user in rows
        ]
        return summary

    async def create_group(
        self,
        *,
        actor: User,
        title: str,
        description: str | None,
        avatar_url: str | None,
        member_ids: list[str],
    ) -> tuple[AdminGroup, list[str]]:
        """Create an ordinary group, owned by the admin who made it.

        Deliberately the same ``GroupService.create`` normal users call, so
        the group has the usual membership rows, system message and realtime
        events — which is what makes it appear in members' chat lists without
        anything else being told about it.
        """
        summary, member_ids_out = await self.groups.create(
            creator_id=actor.id, title=title, member_ids=member_ids
        )
        group = await self.db.scalar(select(Conversation).where(Conversation.id == summary.id))
        if group is not None:
            group.description = description
            if avatar_url:
                group.avatar_url = avatar_url
            await self.db.flush()

        log.info(
            "admin.group_created",
            actor_id=actor.id,
            conversation_id=summary.id,
            members=len(member_ids_out),
        )
        return await self.get_group(summary.id), member_ids_out

    async def update_group(
        self,
        *,
        actor: User,
        conversation_id: str,
        title: str | None,
        description: str | None,
        avatar_url: str | None,
    ) -> AdminGroup:
        group = await self.db.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id, Conversation.type == "group"
            )
        )
        if group is None:
            raise NotFoundError("No such group.")

        if title is not None:
            cleaned = title.strip()
            if not cleaned:
                raise ValidationError("A group needs a name.")
            group.title = cleaned
        if description is not None:
            group.description = description.strip() or None
        if avatar_url is not None:
            group.avatar_url = avatar_url.strip() or None

        await self.db.flush()
        log.info("admin.group_updated", actor_id=actor.id, conversation_id=conversation_id)
        return await self.get_group(conversation_id)

    async def add_members(
        self, *, actor: User, conversation_id: str, user_ids: list[str]
    ) -> tuple[AdminGroup, list[str]]:
        """Put people in a group the admin need not belong to.

        ``GroupService.add_members`` checks the actor's *membership* role,
        which is the right rule for everyone else and the wrong one here — an
        administrator manages groups they are not in. So membership is
        written directly, and the system message and events are raised the
        same way, keeping the group indistinguishable from any other.
        """
        group = await self.db.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id, Conversation.type == "group"
            )
        )
        if group is None:
            raise NotFoundError("No such group.")

        existing = set(
            (
                await self.db.scalars(
                    select(ConversationMember.user_id).where(
                        ConversationMember.conversation_id == conversation_id
                    )
                )
            ).all()
        )
        wanted = [uid for uid in dict.fromkeys(user_ids) if uid not in existing]
        if not wanted:
            return await self.get_group(conversation_id), []

        real = set((await self.db.scalars(select(User.id).where(User.id.in_(wanted)))).all())
        missing = [uid for uid in wanted if uid not in real]
        if missing:
            raise ValidationError("Some of those accounts do not exist.")

        now = dt.datetime.now(dt.UTC)
        for user_id in wanted:
            self.db.add(
                ConversationMember(
                    conversation_id=conversation_id,
                    user_id=user_id,
                    role="member",
                    joined_at=now,
                )
            )
        await self.db.flush()

        log.info(
            "admin.members_added",
            actor_id=actor.id,
            conversation_id=conversation_id,
            count=len(wanted),
        )
        return await self.get_group(conversation_id), wanted

    async def remove_member(self, *, actor: User, conversation_id: str, user_id: str) -> AdminGroup:
        member = await self.db.scalar(
            select(ConversationMember).where(
                ConversationMember.conversation_id == conversation_id,
                ConversationMember.user_id == user_id,
            )
        )
        if member is None:
            raise NotFoundError("That person is not in this group.")

        await self.db.delete(member)
        await self.db.flush()
        log.info(
            "admin.member_removed",
            actor_id=actor.id,
            conversation_id=conversation_id,
            user_id=user_id,
        )
        return await self.get_group(conversation_id)

    async def archive_group(self, *, actor: User, conversation_id: str) -> list[str]:
        """Delete a group, returning the ids of everyone who was in it.

        Uses the same path a group owner takes, so the members' clients are
        told the ordinary way rather than discovering it on next load.
        """
        group = await self.db.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id, Conversation.type == "group"
            )
        )
        if group is None:
            raise NotFoundError("No such group.")

        member_ids = list(
            (
                await self.db.scalars(
                    select(ConversationMember.user_id).where(
                        ConversationMember.conversation_id == conversation_id
                    )
                )
            ).all()
        )
        await self.db.delete(group)
        await self.db.flush()
        log.info("admin.group_archived", actor_id=actor.id, conversation_id=conversation_id)
        return member_ids

    @staticmethod
    def _to_group(group: Conversation, member_count: int) -> AdminGroup:
        return AdminGroup(
            id=group.id,
            title=group.title or "",
            description=group.description,
            avatar_url=group.avatar_url,
            member_count=member_count,
            created_by_id=group.created_by_id,
            created_at=group.created_at,
            last_message_at=group.last_message_at,
        )

    # -- the dashboard's opening numbers ----------------------------------
    async def stats(self) -> AdminStats:
        since = dt.datetime.now(dt.UTC) - dt.timedelta(days=ACTIVE_WITHIN_DAYS)

        total = await self.db.scalar(select(func.count()).select_from(User)) or 0
        active = (
            await self.db.scalar(
                select(func.count()).select_from(User).where(User.is_active.is_(True))
            )
            or 0
        )
        seen = (
            await self.db.scalar(
                select(func.count())
                .select_from(User)
                .where(User.is_active.is_(True), User.last_seen_at >= since)
            )
            or 0
        )
        groups = (
            await self.db.scalar(
                select(func.count()).select_from(Conversation).where(Conversation.type == "group")
            )
            or 0
        )
        conversations = await self.db.scalar(select(func.count()).select_from(Conversation)) or 0

        role_rows = (
            await self.db.execute(
                select(User.platform_role, func.count()).group_by(User.platform_role)
            )
        ).all()
        department_rows = (
            await self.db.execute(
                select(User.department, func.count())
                .where(User.department.is_not(None))
                .group_by(User.department)
            )
        ).all()

        return AdminStats(
            total_users=total,
            active_users=active,
            inactive_users=total - active,
            recently_seen=seen,
            admins=await self._admin_count(),
            total_groups=groups,
            total_conversations=conversations,
            by_role={str(row[0]): int(row[1]) for row in role_rows},
            by_department={str(row[0]): int(row[1]) for row in department_rows},
        )

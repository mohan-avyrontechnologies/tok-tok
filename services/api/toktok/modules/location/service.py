"""Starting, feeding and stopping a location share.

## A share is a message

Everything here hangs off one: the share row points at a message, and that
message is created through `MessageService.send` like any other. That is not
tidiness, it is the permission model. A share is visible to exactly the
people who can see the message, which means there is no second access-control
path to get wrong — no sharing-specific grant table, no "who can see this
pin" question, and a conversation somebody is removed from takes its shares
with it.

It also means a location arrives in the thread the way a photo does: with a
sequence number, a read receipt, a conversation bump, and a push to whoever
is offline. None of that is reimplemented here.

## Why the server decides when a share is over

The client has a state machine for the same question — `sharing.ts` — and
they are not redundant. The client's exists so a phone stops *publishing*
when its share expires, including when it was killed and relaunched. The
server's exists because the client may never run again: an app uninstalled
mid-share would otherwise leave a live marker on everyone else's map for
ever.

So `is_live` is computed from the instant on every read rather than trusted
from a column. A sweep that closes expired shares is a tidiness job, not a
correctness one, and the system is correct before it runs.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.core.errors import NotFoundError, PermissionDeniedError, ValidationError
from toktok.core.ids import new_id
from toktok.db.models import LocationPoint, LocationShare, Message
from toktok.logging import get_logger
from toktok.modules.conversations.service import ConversationService
from toktok.modules.location.schemas import (
    LocationPointOut,
    ShareOut,
    ShareTrackOut,
)
from toktok.modules.messages.service import MessageService

log = get_logger(__name__)

#: The most points a single track read will return.
#:
#: An eight-hour share publishing every twenty seconds is roughly fourteen
#: hundred points, and no map needs that to draw a line somebody glances at.
#: The cap is reported rather than hidden, so a client that wants the rest
#: knows there is a rest.
MAX_TRACK_POINTS = 500


class LocationService:
    def __init__(self, db: AsyncSession, messages: MessageService | None = None) -> None:
        self.db = db
        self.conversations = ConversationService(db)
        self.messages = messages or MessageService(db)

    # -- starting ---------------------------------------------------------
    async def start(
        self,
        *,
        user_id: str,
        conversation_id: str,
        kind: str,
        latitude: float,
        longitude: float,
        accuracy_m: float | None,
        minutes: int | None,
        message_id: str | None,
    ) -> ShareOut:
        """Put a location into a conversation.

        The message, the share and the first point are one transaction. A
        share row with no message would be unreachable, and a message with no
        share would render as an empty bubble — both are states no client
        could recover from, so neither is allowed to exist.
        """
        # Two different mistakes, two different messages. A caller that sent
        # a duration for a pin has misunderstood the kinds; one that omitted
        # it for a live share has lost a field somewhere.
        if kind == "pin" and minutes is not None:
            raise ValidationError("A pinned location does not have a duration.")
        if kind == "live" and minutes is None:
            raise ValidationError("A live location needs to know how long to share for.")

        # Checked before anything is written, and by the same rule every
        # other message obeys.
        await self.conversations.require_can_post(conversation_id, user_id)

        now = dt.datetime.now(dt.UTC)
        expires_at = now + dt.timedelta(minutes=minutes) if minutes is not None else None

        message, created = await self.messages.send(
            conversation_id=conversation_id,
            sender_id=user_id,
            message_id=message_id,
            # No body. The coordinates are the content and they live in the
            # share; putting "Shared a location" in the body would put a
            # sentence nobody wrote into the translation pipeline, the
            # announcement line and the search index.
            body=None,
            message_type="location",
        )

        if not created:
            # An idempotent retry of the same send. The share already exists;
            # returning it is the whole point of the client passing an id.
            existing = await self.db.scalar(
                select(LocationShare).where(LocationShare.message_id == message.id)
            )
            if existing is not None:
                return await self._to_out(existing, conversation_id)

        share = LocationShare(
            id=new_id(),
            message_id=message.id,
            user_id=user_id,
            kind=kind,
            expires_at=expires_at,
        )
        self.db.add(share)
        await self.db.flush()

        await self._add_point(
            share=share,
            user_id=user_id,
            latitude=latitude,
            longitude=longitude,
            accuracy_m=accuracy_m,
            recorded_at=now,
        )
        await self.db.flush()

        log.info("location.share_started", kind=kind, minutes=minutes)
        return await self._to_out(share, conversation_id)

    # -- feeding ----------------------------------------------------------
    async def publish(
        self,
        *,
        share_id: str,
        user_id: str,
        latitude: float,
        longitude: float,
        accuracy_m: float | None,
        recorded_at: dt.datetime,
    ) -> ShareOut:
        """Add a position to a running share.

        Refuses for a share that is over, rather than accepting the point and
        dropping it. A phone whose share expired while it was offline will
        try to flush a queue on reconnect, and it needs to be told to stop
        rather than to keep trying — an accepted-but-ignored point looks like
        success and the queue never drains.
        """
        share = await self._owned(share_id, user_id)

        if share.kind != "live":
            raise ValidationError("A pinned location does not move.")

        now = dt.datetime.now(dt.UTC)
        if not self._is_live(share, now):
            raise ValidationError("That share has already ended.")

        await self._add_point(
            share=share,
            user_id=user_id,
            latitude=latitude,
            longitude=longitude,
            accuracy_m=accuracy_m,
            recorded_at=recorded_at,
        )
        await self.db.flush()
        return await self._to_out(share)

    # -- stopping ---------------------------------------------------------
    async def stop(self, *, share_id: str, user_id: str, reason: str) -> ShareOut:
        """End a share.

        Idempotent. The stop button and an expiry can land in either order,
        and a second stop is not an error — it is the same answer arriving
        twice, which on a flaky network is normal.
        """
        share = await self._owned(share_id, user_id)

        if share.ended_at is None:
            now = dt.datetime.now(dt.UTC)
            # Timed at the expiry when it had already run out, so the
            # recipient is told when it really ended rather than when
            # somebody noticed.
            ended_at = share.expires_at if not self._is_live(share, now) else now
            await self.db.execute(
                update(LocationShare)
                .where(LocationShare.id == share.id)
                .values(
                    ended_at=ended_at or now,
                    end_reason="expired" if ended_at != now else reason,
                )
            )
            await self.db.flush()
            await self.db.refresh(share)
            log.info("location.share_stopped", reason=share.end_reason)

        return await self._to_out(share)

    # -- reading ----------------------------------------------------------
    async def track(self, *, share_id: str, user_id: str) -> ShareTrackOut:
        """The share and its path, for whoever can see the message.

        Readable by anyone in the conversation rather than only by the owner:
        the whole point is that other people watch it. `require_member` is
        the same check the thread itself uses.
        """
        share = await self._visible(share_id, user_id)

        rows = (
            (
                await self.db.execute(
                    select(LocationPoint)
                    .where(LocationPoint.share_id == share.id)
                    .order_by(LocationPoint.recorded_at)
                    .limit(MAX_TRACK_POINTS + 1)
                )
            )
            .scalars()
            .all()
        )

        truncated = len(rows) > MAX_TRACK_POINTS
        points = list(rows[:MAX_TRACK_POINTS])

        return ShareTrackOut(
            share=await self._to_out(share),
            points=[self._point_out(p) for p in points],
            truncated=truncated,
        )

    async def track_by_message(self, *, message_id: str, user_id: str) -> ShareTrackOut:
        """The same read, found by the message instead of the share.

        Which is how every client actually arrives: a thread renders a
        message of type `location` and has no share id, because the share is
        a row hanging off the message rather than something the message
        carries. Giving the bubble a lookup is cheaper than putting the whole
        share — expiry, latest point and all — into every message payload,
        where it would be fetched for every message in the thread and stale
        the moment a live one moved.
        """
        share = await self.db.scalar(
            select(LocationShare).where(LocationShare.message_id == message_id)
        )
        if share is None:
            raise NotFoundError("That message has no location on it.")
        return await self.track(share_id=share.id, user_id=user_id)

    # -- internals --------------------------------------------------------
    async def _owned(self, share_id: str, user_id: str) -> LocationShare:
        share = await self.db.scalar(select(LocationShare).where(LocationShare.id == share_id))
        if share is None:
            raise NotFoundError("That share does not exist.")
        if share.user_id != user_id:
            # Only the person sharing may feed or stop it. Deliberately not a
            # 404: they can see the share in the thread, so pretending it
            # does not exist would be confusing rather than protective.
            raise PermissionDeniedError("Only the person sharing can change it.")
        return share

    async def _visible(self, share_id: str, user_id: str) -> LocationShare:
        share = await self.db.scalar(select(LocationShare).where(LocationShare.id == share_id))
        if share is None:
            raise NotFoundError("That share does not exist.")
        conversation_id = await self._conversation_of(share)
        await self.conversations.require_member(conversation_id, user_id)
        return share

    async def _conversation_of(self, share: LocationShare) -> str:
        conversation_id = await self.db.scalar(
            select(Message.conversation_id).where(Message.id == share.message_id)
        )
        if conversation_id is None:  # pragma: no cover - the FK prevents it
            raise NotFoundError("That share does not exist.")
        return conversation_id

    async def _add_point(
        self,
        *,
        share: LocationShare,
        user_id: str,
        latitude: float,
        longitude: float,
        accuracy_m: float | None,
        recorded_at: dt.datetime,
    ) -> None:
        self.db.add(
            LocationPoint(
                id=new_id(),
                user_id=user_id,
                share_id=share.id,
                latitude=latitude,
                longitude=longitude,
                accuracy_m=accuracy_m,
                recorded_at=recorded_at,
            )
        )

    @staticmethod
    def _is_live(share: LocationShare, now: dt.datetime) -> bool:
        """Whether this share is running, asked of the clock and not a column.

        A pin is never live — it is one coordinate and done. A live share is
        live until it is stopped or its instant passes, and the instant is
        authoritative: a sweep that has not run yet does not make an expired
        share live.
        """
        if share.kind != "live":
            return False
        if share.ended_at is not None:
            return False
        return share.expires_at is not None and share.expires_at > now

    @staticmethod
    def _point_out(point: LocationPoint) -> LocationPointOut:
        return LocationPointOut(
            latitude=point.latitude,
            longitude=point.longitude,
            accuracy_m=point.accuracy_m,
            recorded_at=point.recorded_at,
        )

    async def _to_out(self, share: LocationShare, conversation_id: str | None = None) -> ShareOut:
        latest = await self.db.scalar(
            select(LocationPoint)
            .where(LocationPoint.share_id == share.id)
            .order_by(desc(LocationPoint.recorded_at))
            .limit(1)
        )
        return ShareOut(
            id=share.id,
            message_id=share.message_id,
            conversation_id=conversation_id or await self._conversation_of(share),
            user_id=share.user_id,
            kind=share.kind,  # type: ignore[arg-type]
            expires_at=share.expires_at,
            ended_at=share.ended_at,
            end_reason=share.end_reason,  # type: ignore[arg-type]
            is_live=self._is_live(share, dt.datetime.now(dt.UTC)),
            latest=self._point_out(latest) if latest is not None else None,
        )

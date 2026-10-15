"""Location module — sharing where you are, into a conversation.

Four endpoints and no more, because a share is a message and everything else
about it already exists: it is listed by the thread, read by the people in
the thread, and deleted when the thread is. There is no "my shares" list and
no sharing-specific permission check.

Nothing here touches history, places or geofences. Those are separate
consents and will be a separate module; mixing them would mean one endpoint
whose behaviour depends on three switches.
"""

from __future__ import annotations

from fastapi import APIRouter, status

from toktok.api.deps import CurrentUserId, DbSession, SioDep
from toktok.modules.location.schemas import (
    PublishPointRequest,
    ShareOut,
    ShareTrackOut,
    StartShareRequest,
    StopShareRequest,
)
from toktok.modules.location.service import LocationService
from toktok.realtime.broadcast import broadcast_location_ended, broadcast_location_updated

router = APIRouter(prefix="/location", tags=["location"])


@router.post(
    "/shares",
    response_model=ShareOut,
    status_code=status.HTTP_201_CREATED,
    summary="Share a location into a conversation",
)
async def start_share(
    body: StartShareRequest, db: DbSession, user_id: CurrentUserId, sio: SioDep
) -> ShareOut:
    """Drop a pin, or start sharing live.

    Creates the message too, in the same transaction — see the service for
    why those cannot be separate requests. The ordinary `message:new` goes
    out through the message path, so a client that knows nothing about
    location still sees something arrive in the thread.
    """
    share = await LocationService(db).start(
        user_id=user_id,
        conversation_id=body.conversation_id,
        kind=body.kind,
        latitude=body.latitude,
        longitude=body.longitude,
        accuracy_m=body.accuracy_m,
        minutes=body.minutes,
        message_id=body.message_id,
    )
    # The first position, so a thread that is already open draws the marker
    # without refetching.
    await broadcast_location_updated(sio, share)
    return share


@router.post(
    "/shares/{share_id}/points",
    response_model=ShareOut,
    summary="Add a position to a live share",
)
async def publish_point(
    share_id: str,
    body: PublishPointRequest,
    db: DbSession,
    user_id: CurrentUserId,
    sio: SioDep,
) -> ShareOut:
    """Move the marker.

    Called by the phone that is sharing, on its own throttle — see
    `shouldPublish` in `sharing.ts`. The server does not rate-limit these
    beyond the share's own lifetime: a client publishing too often is a bug
    worth seeing rather than one worth hiding, and the share ends on its own
    either way.
    """
    share = await LocationService(db).publish(
        share_id=share_id,
        user_id=user_id,
        latitude=body.latitude,
        longitude=body.longitude,
        accuracy_m=body.accuracy_m,
        recorded_at=body.recorded_at,
    )
    await broadcast_location_updated(sio, share)
    return share


@router.post(
    "/shares/{share_id}/stop",
    response_model=ShareOut,
    summary="Stop a live share",
)
async def stop_share(
    share_id: str,
    body: StopShareRequest,
    db: DbSession,
    user_id: CurrentUserId,
    sio: SioDep,
) -> ShareOut:
    """End it now.

    Idempotent, because the stop button and an expiry can land in either
    order and a second stop is the same answer arriving twice.
    """
    share = await LocationService(db).stop(share_id=share_id, user_id=user_id, reason=body.reason)
    await broadcast_location_ended(sio, share)
    return share


@router.get(
    "/messages/{message_id}/share",
    response_model=ShareTrackOut,
    summary="Read the location on a message",
)
async def read_share_for_message(
    message_id: str, db: DbSession, user_id: CurrentUserId
) -> ShareTrackOut:
    """How a thread finds the share for a bubble it is rendering.

    Declared before the share-id route so the two cannot be confused by the
    path matcher, and kept separate from the message payload so a thread of
    two hundred messages does not carry two hundred shares it will not draw.
    """
    return await LocationService(db).track_by_message(message_id=message_id, user_id=user_id)


@router.get(
    "/shares/{share_id}",
    response_model=ShareTrackOut,
    summary="Read a share and the path so far",
)
async def read_share(share_id: str, db: DbSession, user_id: CurrentUserId) -> ShareTrackOut:
    """What to draw.

    Readable by anyone in the conversation rather than only by the owner —
    the whole point is that other people watch it — and gated by the same
    membership check the thread itself uses.
    """
    return await LocationService(db).track(share_id=share_id, user_id=user_id)

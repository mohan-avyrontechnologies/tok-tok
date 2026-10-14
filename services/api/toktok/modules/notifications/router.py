"""Notifications module — the devices push is sent to.

A registration token is how Firebase names one installation of the app on one
phone. It is issued by the device, changes without warning — a restore from
backup, a reinstall, a clear-data — and means nothing to anyone but FCM. So
the only thing this module does is keep the table of them honest: whoever is
signed in on a device owns its token, and a device that signs out gives it up.

Two properties are worth being explicit about, because both are security
boundaries rather than tidiness.

**A token belongs to one account at a time.** The column is unique, and
registering upserts on it. When a second person signs in on a borrowed phone,
the row moves to them — it is not duplicated. Without that, the first
account's reminders would keep arriving on a phone somebody else is holding,
and the notification names the reminder.

**Unregistering is scoped to the caller.** Sign-out sends the token back to be
removed, and the delete is filtered by both token *and* user, so a token
somebody else guessed or scraped cannot be used to silence their phone.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from fastapi import APIRouter, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as pg_insert

from toktok.api.deps import CurrentUserId, DbSession
from toktok.core.ids import new_id
from toktok.db.models import Device
from toktok.logging import get_logger

router = APIRouter(prefix="/notifications", tags=["notifications"])

log = get_logger(__name__)

# FCM registration tokens are around 160 characters today and have grown
# before. The column holds 512; this rejects anything longer with a 422 that
# names the field, rather than a database error naming a constraint.
MAX_TOKEN_LENGTH = 512


class RegisterDeviceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    push_token: str = Field(min_length=8, max_length=MAX_TOKEN_LENGTH)
    # The same vocabulary as the `valid_platform` constraint. Declared as a
    # Literal so an unknown value is a 422 naming the field, and so the
    # generated TypeScript client cannot send one.
    platform: Literal["web", "android", "ios"] = "android"
    # Whether this phone wants message text kept off its lock screen — the
    # app lock's notification option. Sent at registration, which runs on
    # every launch and every sign-in, so a change reaches the server by the
    # next time the app opens without needing an endpoint of its own.
    hide_notification_content: bool = False
    # Whether this phone rings its own reminder alarms natively, so the sweep
    # can address its reminder pushes to a silent channel instead of the one
    # whose sixty-second sound the system plays and nothing can stop.
    #
    # Sent at registration like the flag above, which runs on every launch and
    # every sign-in — so granting the exact-alarm permission, or installing a
    # build that has the ringer, reaches the server by the next app open
    # without an endpoint of its own.
    rings_natively: bool = False
    # Whether this phone can read the whole announcement aloud, so the
    # announcement push can go on a silent channel instead of one whose sound
    # is the nameless recording.
    speaks_natively: bool = False


class DeviceOut(BaseModel):
    id: str
    platform: str
    last_seen_at: dt.datetime | None


@router.put(
    "/devices",
    response_model=DeviceOut,
    status_code=status.HTTP_200_OK,
    summary="Register this device for push, or refresh what is already registered",
)
async def register_device(
    body: RegisterDeviceRequest, db: DbSession, user_id: CurrentUserId
) -> DeviceOut:
    """Claim a push token for the signed-in user.

    ``PUT`` rather than ``POST`` because it is idempotent and the client calls
    it on every launch: a token is not a new resource each time an app starts,
    and FCM hands back the same one until something invalidates it. The app has
    no way to know whether the server already has it, and should not have to
    — so sending it unconditionally has to be free.

    The upsert is on ``push_token``, not on ``(user_id, push_token)``. That is
    what moves a phone from one account to another when somebody else signs in
    on it, instead of leaving two rows and sending the departed user's
    reminders to a device they are no longer holding.
    """
    now = dt.datetime.now(dt.UTC)
    statement = (
        pg_insert(Device)
        .values(
            id=new_id(),
            user_id=user_id,
            platform=body.platform,
            push_token=body.push_token,
            hide_notification_content=body.hide_notification_content,
            rings_natively=body.rings_natively,
            speaks_natively=body.speaks_natively,
            last_seen_at=now,
        )
        .on_conflict_do_update(
            index_elements=[Device.push_token],
            set_={
                "user_id": user_id,
                "platform": body.platform,
                "hide_notification_content": body.hide_notification_content,
                "rings_natively": body.rings_natively,
                "speaks_natively": body.speaks_natively,
                "last_seen_at": now,
                "updated_at": now,
            },
        )
        # Columns rather than the entity: this is a Core upsert, and asking
        # for the mapped class back would drag ORM insert semantics into a
        # statement that does not need them.
        .returning(Device.id, Device.platform, Device.last_seen_at)
    )
    device = (await db.execute(statement)).one()
    return DeviceOut(id=device.id, platform=device.platform, last_seen_at=device.last_seen_at)


@router.delete(
    "/devices",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Stop sending push to this device",
)
async def unregister_device(
    db: DbSession,
    user_id: CurrentUserId,
    push_token: Annotated[
        str,
        Query(min_length=8, max_length=MAX_TOKEN_LENGTH, description="The token to forget."),
    ],
) -> None:
    """Give up a token on sign-out.

    A query parameter rather than a body because ``DELETE`` bodies are
    optional in HTTP and dropped by enough proxies and client libraries to be
    a poor place for the only field that matters.

    Deleting a token that is not there is a success, not a 404. The client
    calls this while signing out and must not be left holding an error over a
    row that is already in the state it asked for — and a 404 would also
    confirm to a caller whether an arbitrary token exists.
    """
    await db.execute(
        delete(Device).where(Device.user_id == user_id, Device.push_token == push_token)
    )

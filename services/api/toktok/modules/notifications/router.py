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
from sqlalchemy import delete, desc, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from toktok.api.deps import CurrentUserId, DbSession
from toktok.core.ids import new_id
from toktok.db.models import Device, Message, NotificationDelivery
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


class DeviceListResponse(BaseModel):
    devices: list[DeviceOut] = []


@router.get(
    "/devices",
    response_model=DeviceListResponse,
    summary="What is registered for push on this account",
)
async def list_devices(db: DbSession, user_id: CurrentUserId) -> DeviceListResponse:
    """Whether a token exists, and when the server last accepted it.

    Read-only, and that is the point: the health screen needs to *check*
    registration without changing it. The registering `PUT` would also answer
    the question, by re-registering — which is a write on a diagnostic screen
    and would mask exactly the fault being looked for, a token the server has
    pruned.

    The token itself is deliberately not returned. It is a bearer-ish string
    for one phone's notifications, the screen only needs its age, and
    nothing good comes of putting it on a display somebody is about to
    screenshot.
    """
    rows = await db.execute(
        select(Device.id, Device.platform, Device.last_seen_at)
        .where(Device.user_id == user_id)
        .order_by(desc(Device.last_seen_at))
    )
    return DeviceListResponse(
        devices=[
            DeviceOut(id=row.id, platform=row.platform, last_seen_at=row.last_seen_at)
            for row in rows
        ]
    )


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


# ---------------------------------------------------------------------------
# The delivery log
#
# "Why was message X silent" used to be answered with a USB cable and a
# logcat, five times, and three of those turned out to be somewhere nobody
# had looked. These two endpoints are the replacement: the worker records the
# path as it walks it, the phone reports what it did when the push landed,
# and the health screen reads the result.
# ---------------------------------------------------------------------------

#: Beyond this a message is late, not slow.
#:
#: Measured from the server accepting it to the phone having it. Production
#: has been measured repeatedly at 260 to 520 milliseconds, so ten seconds is
#: twenty times the normal case: not a threshold to tune, a line past which
#: something is wrong. The fifteen-second delays reported in this project
#: turned out to be a thread that never refetched rather than slow delivery,
#: and this is what would have said so on the first report.
LATE_AFTER_MS = 10_000


class ReceiptRequest(BaseModel):
    """What the phone did with a notification."""

    model_config = ConfigDict(extra="forbid")

    message_id: Annotated[str, Field(min_length=1, max_length=64)]
    #: How long ago the phone received it, by its own clock.
    #:
    #: A duration rather than an instant, deliberately. A phone's absolute
    #: clock can be minutes out — and a skewed clock would produce a latency
    #: reading that is wrong in a way nobody could spot — while the gap
    #: between two readings of the same clock is sound whatever it is set to.
    age_ms: Annotated[int, Field(ge=0, le=3_600_000)] = 0
    #: Shown, spoken, or the engine's refusal. The app's own words.
    detail: Annotated[str, Field(max_length=200)] | None = None


class DeliveryOut(BaseModel):
    """One person's path for one message."""

    message_id: str
    created_at: dt.datetime
    route: str
    category: str | None
    addressed: bool
    announced: bool
    push_channel: str | None
    push_sent_at: dt.datetime | None
    push_ok: bool | None
    push_detail: str | None
    speak_sent_at: dt.datetime | None
    speak_ok: bool | None
    speak_detail: str | None
    received_at: dt.datetime | None
    latency_ms: int | None
    client_detail: str | None
    #: True when the phone had it more than `LATE_AFTER_MS` after the server
    #: accepted it. Computed rather than stored: the threshold is a judgement
    #: and judgements should not be frozen into old rows.
    late: bool


class DeliveryListResponse(BaseModel):
    deliveries: list[DeliveryOut] = []
    #: What counts as late, so the screen does not restate it independently.
    late_after_ms: int = LATE_AFTER_MS


def _delivery_out(row: NotificationDelivery) -> DeliveryOut:
    return DeliveryOut(
        message_id=row.message_id,
        created_at=row.created_at,
        route=row.route,
        category=row.category,
        addressed=row.addressed,
        announced=row.announced,
        push_channel=row.push_channel,
        push_sent_at=row.push_sent_at,
        push_ok=row.push_ok,
        push_detail=row.push_detail,
        speak_sent_at=row.speak_sent_at,
        speak_ok=row.speak_ok,
        speak_detail=row.speak_detail,
        received_at=row.received_at,
        latency_ms=row.latency_ms,
        client_detail=row.client_detail,
        late=row.latency_ms is not None and row.latency_ms > LATE_AFTER_MS,
    )


@router.get(
    "/deliveries",
    response_model=DeliveryListResponse,
    summary="Why recent messages made a sound, or did not",
)
async def list_deliveries(
    db: DbSession,
    user_id: CurrentUserId,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    message_id: Annotated[str | None, Query(max_length=64)] = None,
) -> DeliveryListResponse:
    """The log for the signed-in person, newest first.

    Scoped to the caller as recipient, which is the only scope that makes
    sense: the rows say what reached *them*, and somebody else's delivery
    says what reached a phone they do not hold.

    `message_id` answers the single question this exists for — "why was that
    one silent" — without the caller having to page through a list to find
    it.
    """
    query = select(NotificationDelivery).where(NotificationDelivery.recipient_id == user_id)
    if message_id:
        query = query.where(NotificationDelivery.message_id == message_id)
    rows = await db.scalars(query.order_by(desc(NotificationDelivery.created_at)).limit(limit))
    return DeliveryListResponse(deliveries=[_delivery_out(row) for row in rows])


@router.post(
    "/receipts",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="This phone received a notification",
)
async def record_receipt(
    body: ReceiptRequest, db: DbSession, user_id: CurrentUserId
) -> None:
    """Complete the row with what happened at the other end.

    ## Why the phone has to tell us

    Everything before this point is what the *server* did. Whether a sound
    came out of a phone is a fact only the phone has, and the gap between
    those two is where this feature spent its worst days: a push the provider
    accepted, a channel that existed, and silence in the room.

    ## What it cannot cover, said plainly

    A notification that arrives while the app is not running executes no
    JavaScript, so nothing reports it. Those rows keep a null `received_at`
    for ever, and that is honest — reading it as "lost" would mark every
    closed-app delivery as a failure, which is most of them and the ones that
    work best.

    Idempotent, and first report wins: a notification can be delivered and
    then tapped, and the interesting instant is the arrival rather than the
    attention.
    """
    # When the server accepted the message, which is the start of the clock.
    accepted_at = await db.scalar(
        select(Message.created_at).where(Message.id == body.message_id)
    )
    row = await db.scalar(
        select(NotificationDelivery).where(
            NotificationDelivery.message_id == body.message_id,
            NotificationDelivery.recipient_id == user_id,
        )
    )
    # No row is not an error. The worker writes after it sends, and a push
    # that beats its own log — which happens, the provider is fast — would
    # otherwise make the phone look wrong for being quick.
    if row is None or row.received_at is not None:
        return

    now = dt.datetime.now(dt.UTC)
    received_at = now - dt.timedelta(milliseconds=body.age_ms)
    row.received_at = received_at
    row.client_detail = body.detail
    if accepted_at is not None:
        row.latency_ms = max(0, int((received_at - accepted_at).total_seconds() * 1000))
        if row.latency_ms > LATE_AFTER_MS:
            # Worth a line in the server's own log as well as the column:
            # somebody reading the logs for a bad hour should not have to
            # know this table exists to notice that delivery was the problem.
            log.warning(
                "notification.late",
                message_id=body.message_id,
                latency_ms=row.latency_ms,
                route=row.route,
                channel=row.push_channel,
            )

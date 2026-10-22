"""Push, for the people a socket could not reach.

The socket is the first half of delivery and covers everyone with the app
open. This is the other half: the phone in a pocket, the app swiped away, the
laptop shut. Without it a message sent at eleven at night is read whenever the
recipient next happens to open Tok-Tok, which for a chat product is the same
as not having been sent.

Three rules decide who hears about a message, and each exists because
violating it produces a specific annoyance rather than a specific bug.

**Not the sender.** Obvious, and still worth a line: their own devices are in
the conversation's membership like everyone else's.

**Not someone who is connected.** Presence is the closest thing the server has
to "the app is in front of them", and someone with the app open already got
the socket event — the in-app banner is the right way to tell them, and a
system notification on top of it is noise. This is also what keeps push off
the device that is *sending*, on the other phone the same person has open.

**Not a muted conversation.** ``muted_until`` is a person saying, in advance,
that this conversation is not worth interrupting them for. Honouring it only
in the UI while still buzzing the phone would make the setting a lie.

Everything here is best-effort and swallows its own failures. A notification
that did not go out is worth a log line; it is not worth failing a job that
will be retried and send the notification twice.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import Row, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.core.announcements import announcement_line, clip_name
from toktok.db.models import Conversation, ConversationMember, Device, Message, Profile
from toktok.db.session import session_scope
from toktok.logging import get_logger
from toktok.modules.messages import announce
from toktok.providers.registry import get_llm_provider, get_push_provider
from toktok.realtime import presence
from toktok.realtime.events import (
    MessageAnnouncedPayload,
    MessageClassifiedPayload,
    ServerEvent,
)
from toktok_worker import emit
from toktok_worker.tasks.delivery_log import DeliveryLog, summarise

log = get_logger(__name__)

# The Android channel the app creates for conversation notifications. It has
# to match `CHANNELS.message` in apps/mobile/lib/alarms.ts — a name the device
# does not know falls back to a silent default, which looks like push being
# broken rather than misaddressed.
MESSAGE_CHANNEL = "messages"

# The same notifications, for a phone that has asked to keep message text
# off its lock screen — the app lock's notification option.
#
# A separate channel and not a flag on the payload, because on Android
# lock-screen visibility is a property of the channel and a channel's
# settings freeze the moment it is created. There is no way to turn
# visibility down on a channel that already exists; the only way to ship
# different settings is a different id.
#
# `-v1` because that freezing applies here too: if this channel's settings
# ever need to change, the id has to change with them.
PRIVATE_MESSAGE_CHANNEL = "messages-private-v1"

# The silent announcement channel, no longer used by this module.
#
# Kept named here because the phone still *creates* it, and
# `AnnounceSpeakerService` still reads its importance to tell whether the
# person has switched announcements off. What changed is that nothing is ever
# *sent* on it.
#
# It was sent to any phone reporting `speaks_natively`, so the native speaker
# could say the whole line without the nameless clip playing over it. The
# reasoning was sound and the premise was not: the service is woken by a
# data-only push, Samsung drops those for a sleeping app, and Firebase demotes
# high-priority messages that never draw a notification. A silent channel plus
# a service that does not run is silence, reliably, and that is what shipped.
ANNOUNCE_SILENT_CHANNEL = "announce-silent-v1"

# Half a second of chime, for a phone that reads the whole line aloud.
#
# The third answer to one question, and the first that does not trade away
# something that matters.
#
# *The clip alone* said "you got a work message" and could not say a name,
# because it is recorded before any message exists. *The silent channel* let
# the native speaker say the name, and shipped as silence whenever the
# service did not run — which was always, for a different reason than
# anybody thought. *The clip plus the speaker* was audible and correct and
# played a bundled male clip over the live female voice, two people talking
# at once.
#
# A tone has no words to collide with. The chime guarantees audibility the
# way the clip did, because the system plays a channel's sound whether or not
# this app can run; the voice that follows says what arrived and whose it is;
# and when the speech does not run, the chime has already played.
#
# One channel, not eighteen: a tone has no language and no category. Created
# by `CHANNELS.announceChime` in `lib/alarms.ts`, and the sound is a build
# resource, so it arrives with a new APK rather than over the air.
ANNOUNCE_CHIME_CHANNEL = "announce-chime-v1"

# What a message says when its content is not text. The body of a push
# notification appears on a lock screen, so this is also the privacy line:
# a voice note's transcript is not put on it.
_PLACEHOLDER_BY_TYPE = {
    "voice": "Sent a voice message",
    "image": "Sent a photo",
    "file": "Sent a file",
}

# Lock screens truncate, but the payload travels regardless and FCM caps the
# whole message at 4KB. Cutting here keeps a pasted wall of text from eating
# that budget — and from sitting in Google's logs in full.
MAX_BODY_CHARS = 180


async def push_message(ctx: dict[str, Any], message_id: str) -> dict[str, Any]:
    """Classify the message, label it, and tell whoever should hear about it.

    Takes an id rather than the message itself. The row is already committed
    by the time this runs, and re-reading it means a message edited or deleted
    in the second between sending and notifying is not announced in its old
    form.

    Three things leave this job, and they go to different people:

    **The label** goes to the whole conversation, over the socket. Everyone
    draws the same word on their copy of the message, and it arrives a moment
    after the words do because the model runs after delivery.

    **The announcement** goes to the people it was meant for, in their own
    name and language — over the socket if they have the app open, and as a
    push notification if they do not. Two transports because a tab can speak
    and a closed app cannot.

    **The ordinary notification** goes to everyone else who is offline,
    exactly as it did before any of this existed.
    """
    provider = get_push_provider()
    redis: Redis = ctx["redis"]

    async with session_scope() as db:
        message = await db.scalar(select(Message).where(Message.id == message_id))
        if message is None or message.deleted_at is not None:
            # Deleted between the send and this job. Nothing to announce.
            return {"skipped": "gone"}
        if message.type == "system":
            # "Uday joined the group" is bookkeeping. It belongs in the thread
            # and nowhere near a lock screen.
            return {"skipped": "system"}

        sender_name = await db.scalar(
            select(Profile.display_name).where(Profile.user_id == message.sender_id)
        )
        conversation = await db.scalar(
            select(Conversation).where(Conversation.id == message.conversation_id)
        )
        recipient_ids = await _recipients(db, message)

        # Classified before anything else, so the label reaches the thread
        # even when every recipient is online and no push goes out at all.
        category, addressed = await announce.classify(db, get_llm_provider(), message)

        announced: dict[str, tuple[str | None, str | None]] = {}
        if category is not None and recipient_ids:
            announced = await announce.recipients(
                db,
                message=message,
                candidates=recipient_ids,
                category=category,
                addressed=addressed,
            )

        online: set[str] = set()
        if recipient_ids:
            online = {
                user_id
                for user_id, status in (await presence.snapshot(redis, recipient_ids)).items()
                if status == "online"
            }
        offline = [user_id for user_id in recipient_ids if user_id not in online]

        # The path records itself from here. See `delivery_log.py`: five of
        # the six places this can fail have failed, and every investigation
        # started with a USB cable because none of them left a trace.
        deliveries = DeliveryLog(message_id=message_id)
        classified_at = dt.datetime.now(dt.UTC) if category is not None else None
        for recipient_id in recipient_ids:
            deliveries.decided(
                recipient_id,
                # The presence check is the single most common explanation
                # for an unexplained silence: a phone the server believed was
                # online, so no push was ever sent.
                route="socket" if recipient_id in online else "push",
                category=category,
                addressed=recipient_id in addressed,
                announced=recipient_id in announced,
                classified_at=classified_at,
            )

        devices = (
            (
                await db.execute(
                    select(
                        Device.user_id,
                        Device.push_token,
                        Device.hide_notification_content,
                        Device.speaks_natively,
                    ).where(Device.user_id.in_(offline))
                )
            ).all()
            if offline
            else []
        )

    conversation_id = message.conversation_id

    # --- the label, to everyone looking ------------------------------------
    if category is not None:
        await emit.to_conversation(
            ServerEvent.MESSAGE_CLASSIFIED.value,
            # Its own event, not a `message:updated`. That one carries the
            # body and every client applies it, so announcing a label
            # through it would send `body: null` and blank the message on
            # every open thread.
            MessageClassifiedPayload(
                id=message.id,
                conversation_id=conversation_id,
                category=category,
            ).model_dump(mode="json"),
            conversation_id=conversation_id,
        )

    # No `sender=`, deliberately, and the capability is left in place rather
    # than torn out. Naming the sender was asked for and then unasked for: two
    # proper nouns in a line somebody hears across a room is more than it can
    # carry, and the recipient's own name is the half that makes them look up.
    #
    # Re-enabling it is this one keyword argument — the templates, the client
    # copy in `packages/contracts` and the tests for all four combinations are
    # all still here and still passing.
    lines: dict[str, str] = {
        user_id: announcement_line(name=name, category=category or "", language=language)
        for user_id, (name, language) in announced.items()
    }

    # --- the announcement, to people who are here --------------------------
    spoken = 0
    for user_id in announced:
        if user_id not in online:
            continue
        await emit.to_user(
            ServerEvent.MESSAGE_ANNOUNCED.value,
            MessageAnnouncedPayload(
                message_id=message.id,
                conversation_id=conversation_id,
                category=category or "",
                line=lines[user_id],
                language=announced[user_id][1],
            ).model_dump(mode="json"),
            user_id=user_id,
        )
        spoken += 1

    if not devices:
        # Nobody offline has a phone registered, so there is nothing to send
        # to — and this is the single most valuable row in the table.
        #
        # "The provider refused" and "there was nothing to send to" produce
        # the same silence and have opposite fixes: wait, versus get the
        # phone to register again. A reinstall, a sign-out, or a token the
        # server pruned all land here, and until now the only trace was a
        # count in a log line.
        await _store(deliveries, message_id=message_id)
        log.info(
            "push.message",
            message_id=message_id,
            skipped="no devices",
            offline=len(offline),
            category=category,
            spoken=spoken,
            **summarise(deliveries.entries),
        )
        return {
            "skipped": "no devices",
            "offline": len(offline),
            "category": category,
            "spoken": spoken,
            **summarise(deliveries.entries),
        }

    title = _title(sender_name, conversation)
    body = _body(message)
    data: dict[str, str] = {
        "type": "message",
        "conversation_id": conversation_id,
        "message_id": message.id,
    }
    if category is not None:
        # On every push for this message, announced or not: the chat label is
        # drawn from it, and a client already holding the thread uses it
        # without refetching.
        data["category"] = category

    # Everyone getting the same words shares one send; the announced get
    # their own, because the whole point is that the line has their name in
    # it. In the common case — nothing announced — this is one call, as it
    # was before.
    # Split by what each phone asked for rather than by who owns it. The
    # words are identical — only the channel differs, and with it whether
    # the text shows on a lock screen — so this is at most two sends where
    # it used to be one, and exactly one whenever nobody has turned the
    # option on.
    plain = [token for user_id, token, _, _ in devices if user_id not in announced]
    private = {token for _, token, hidden, _ in devices if hidden}
    sent = 0
    invalid: list[str] = []

    for tokens, channel in (
        ([token for token in plain if token not in private], MESSAGE_CHANNEL),
        ([token for token in plain if token in private], PRIVATE_MESSAGE_CHANNEL),
    ):
        if not tokens:
            continue
        sent_at = dt.datetime.now(dt.UTC)
        result = await provider.send(
            tokens=tokens,
            title=title,
            body=body,
            data=data,
            channel=channel,
            tag=f"conversation:{conversation_id}",
        )
        sent += len(result.delivered)
        invalid.extend(result.invalid_tokens)
        _record(
            deliveries,
            devices=devices,
            tokens=tokens,
            result=result,
            channel=channel,
            at=sent_at,
        )

    for user_id, (_name, language) in announced.items():
        mine = [(token, speaks) for owner, token, _, speaks in devices if owner == user_id]
        if not mine:
            continue

        clip = clip_name(category=category or "", language=language)
        announce_data = {
            **data,
            "announce": "1",
            "announce_line": lines[user_id],
            # Which bundled recording to play. A phone that cannot speak uses
            # it as the channel's sound; one that can keeps it as the fallback
            # for an engine with no voice for this language.
            "announce_clip": clip,
            "announce_language": language or "",
        }

        # Split by whether the phone can read the line itself. The words are
        # identical either way; what differs is which side makes the sound,
        # and both making one would mean hearing the announcement twice over
        # itself — once nameless from the system and once in full from the
        # service.
        for speaks in (False, True):
            tokens = [token for token, this_one in mine if this_one is speaks]
            if not tokens:
                continue

            # The chime for a phone that will speak the line itself; the
            # spoken clip for one that cannot. Split by what the phone said
            # it could do, which is the same `speaks` this loop already
            # splits the `speak` push on — so there is one source of truth
            # for the decision and no way for the two halves to disagree.
            #
            # A phone that reports `speaks_natively` and then fails to speak
            # still heard the chime. That is the whole point of it being a
            # sound on a channel rather than something the app plays: the
            # system does it, and the system is always running.
            channel = ANNOUNCE_CHIME_CHANNEL if speaks else clip
            announced_at = dt.datetime.now(dt.UTC)
            result = await provider.send(
                tokens=tokens,
                # The announcement takes the title and the message keeps the
                # body. Replacing both would trade a notification that says
                # what arrived for one that says only what kind of thing it
                # was.
                title=lines[user_id],
                body=body,
                data=announce_data,
                # Chosen above: the chime for a phone that will speak the
                # line, the spoken clip for one that cannot.
                #
                # Either way the sound belongs to the *channel*, which is the
                # part that has survived three designs. A channel is what Do
                # Not Disturb silences, what the notification volume applies
                # to, what a person can switch off on its own, and — the
                # reason it matters most — what the system plays whether or
                # not any of this app can run. The one design that gave that
                # up, a silent channel plus a service that speaks, shipped as
                # silence.
                #
                # For the clip, the channel id *is* the clip name, which is
                # not a shortcut: a channel's settings freeze at creation, so
                # the id has to change when the language does, and one string
                # encoding both category and language leaves the server and
                # the phone no way to disagree. The chime needs none of that
                # — a tone has no language — which is why there is one of it.
                channel=channel,
                tag=f"conversation:{conversation_id}",
            )
            sent += len(result.delivered)
            invalid.extend(result.invalid_tokens)
            _record(
                deliveries,
                devices=devices,
                tokens=tokens,
                result=result,
                channel=channel,
                at=announced_at,
            )

            if not speaks:
                continue

            # The second message, and the only reason there are two.
            #
            # Firebase calls an app's messaging service for a `notification`
            # message **only while the app is in the foreground**. Killed or
            # backgrounded, the system tray draws it and no app code runs at
            # all — which is exactly the case speaking aloud exists for. A
            # data-only message is the reverse: it always reaches the
            # service, at any app state, and draws nothing by itself.
            #
            # So the banner above stays a `notification` message, unchanged
            # and still drawn by the platform, and this carries the line to
            # the native speaker. `ToktokMessagingService` recognises the
            # `speak` marker and deliberately does not hand it to
            # expo-notifications, which would post a blank notification
            # beside the real one.
            #
            # No title and no body on purpose: this is not meant to be seen.
            #
            # ## This message is unreliable by design, and that is now fine
            #
            # It is high priority and always has been, but Firebase documents
            # that an app repeatedly sending high-priority messages which do
            # not result in a user-visible notification gets its high-priority
            # quota reduced — the messages are demoted to normal priority,
            # which Doze then defers. This message never produces a
            # notification, by construction, so it is exactly the pattern that
            # rule targets. On top of that, Samsung drops it outright for an
            # app its battery manager has put to sleep.
            #
            # There is no way to make it dependable: making it visible would
            # mean a second banner beside the real one, which is worse than
            # the problem. So it is no longer load-bearing. The notification
            # above is audible on its own, and this is an upgrade on top of
            # it — when it arrives, the service speaks the line with the name
            # in it; when it does not, the clip already played.
            #
            # `ttl` is the one thing worth adding. A deferred speak push that
            # arrives four minutes late would have the phone announce a
            # message the person has already read, which is worse than not
            # announcing it. Sixty seconds, after which Firebase drops it.
            spoke_at = dt.datetime.now(dt.UTC)
            speech = await provider.send(
                tokens=tokens,
                title="",
                body="",
                data={
                    **announce_data,
                    "speak": "1",
                    # Whether the notification beside this one chimed rather
                    # than spoke. The native speaker needs it for two
                    # decisions it cannot make for itself: do not duck a
                    # chime, and start the line *after* it rather than over
                    # it. Sent rather than inferred, because the server is
                    # what chose the channel.
                    "announce_chime": "1" if speaks else "0",
                },
                channel=None,
                tag=None,
                data_only=True,
                ttl_seconds=60,
            )
            # Deliberately *not* added to `invalid`.
            #
            # This message is unreliable by design — Firebase demotes
            # high-priority messages that draw nothing, and Samsung drops
            # them for a sleeping app — so a failure here is information, not
            # evidence about the device. Feeding it to `prune` meant the
            # least reliable thing in the system could delete the
            # registration that the *visible* notification depends on, and
            # for weeks it did: one announced message arrived, the next had
            # no device at all.
            #
            # Whatever Firebase says about this push, the token stays.
            deliveries.spoke(
                user_id,
                delivered=len(speech.delivered),
                attempted=len(tokens),
                invalid=len(speech.invalid_tokens),
                at=spoke_at,
            )

    await prune(invalid)
    await _store(deliveries, message_id=message_id)
    log.info(
        "push.message",
        message_id=message_id,
        offline=len(offline),
        devices=len(devices),
        delivered=sent,
        category=category,
        announced=len(announced),
        spoken=spoken,
        **summarise(deliveries.entries),
    )
    return {
        "delivered": sent,
        "devices": len(devices),
        "category": category,
        "announced": len(announced),
        "spoken": spoken,
        # The same counts the log line carries, so the job's result and its
        # log cannot disagree — and so a test can assert on one of them.
        **summarise(deliveries.entries),
    }


async def _store(deliveries: DeliveryLog, *, message_id: str) -> None:
    """Write the log, in its own session, never failing the job.

    Its own session because the one that read the message closed before the
    provider was called — deliberately, so a slow vendor holds no row locks.
    And wrapped, because the log is worth nothing if failing to write it can
    fail a notification that has already gone out.
    """
    try:
        async with session_scope() as db:
            await deliveries.write(db)
    except Exception as exc:  # pragma: no cover - defensive
        log.warning("push.delivery_log_failed", message_id=message_id, error=type(exc).__name__)


def _record(
    deliveries: DeliveryLog,
    *,
    devices: Sequence[Row[tuple[str, str, bool, bool]]],
    tokens: list[str],
    result: Any,
    channel: str | None,
    at: dt.datetime,
) -> None:
    """Attribute one provider call to the people whose phones it was for.

    A send goes to tokens; the log is per person. The device rows are the
    only thing that knows which is whose, so the mapping happens here rather
    than in the recorder — which then has nothing in it that knows what a
    device is.
    """
    owners: dict[str, list[str]] = {}
    for user_id, token, *_ in devices:
        if token in tokens:
            owners.setdefault(user_id, []).append(token)

    delivered = set(result.delivered)
    rejected = set(result.invalid_tokens)
    for user_id, theirs in owners.items():
        deliveries.pushed(
            user_id,
            channel=channel,
            delivered=sum(1 for token in theirs if token in delivered),
            attempted=len(theirs),
            invalid=sum(1 for token in theirs if token in rejected),
            at=at,
        )


async def _recipients(db: AsyncSession, message: Message) -> list[str]:
    """Everyone who should hear about this message.

    The membership minus the sender, minus anyone whose mute is still running.
    A mute that has expired is not a mute — ``muted_until`` is a moment, not a
    flag, so the comparison is against now rather than against NULL.
    """
    now = dt.datetime.now(dt.UTC)
    rows = await db.execute(
        select(ConversationMember.user_id, ConversationMember.muted_until).where(
            ConversationMember.conversation_id == message.conversation_id,
            ConversationMember.user_id != message.sender_id,
        )
    )
    return [
        user_id for user_id, muted_until in rows.all() if muted_until is None or muted_until <= now
    ]


def _title(sender_name: str | None, conversation: Conversation | None) -> str:
    """Who it is from, and where.

    A direct message is titled with the sender alone, because the sender *is*
    the conversation. A group needs both — "Uday" over a notification from a
    group of nine says nothing about which nine.
    """
    who = sender_name or "Someone"
    if conversation is not None and conversation.type != "direct" and conversation.title:
        return f"{who} · {conversation.title}"
    return who


def _body(message: Message) -> str:
    """One line describing the message, safe to show on a locked phone."""
    if message.type != "text":
        return _PLACEHOLDER_BY_TYPE.get(message.type, "Sent an attachment")
    text = (message.body or "").strip()
    if not text:
        return "Sent a message"
    if len(text) <= MAX_BODY_CHARS:
        return text
    return text[: MAX_BODY_CHARS - 1].rstrip() + "…"


async def prune(invalid_tokens: list[str]) -> None:
    """Forget tokens the provider called permanently dead.

    Shared with the reminder sweep rather than written twice: an uninstalled
    app will never accept another notification, and keeping its token means
    every future send pays for a call that cannot succeed.

    Deleted by token alone, with no user filter. The provider has just told us
    this token addresses nothing; whose row it is does not change that.
    """
    if not invalid_tokens:
        return

    async with session_scope() as db:
        await db.execute(delete(Device).where(Device.push_token.in_(invalid_tokens)))
    log.info("push.pruned_devices", count=len(invalid_tokens))

"""The obligation engine's two background jobs.

`read_recording_obligations` runs after a transcription lands, turning the
action items of a meeting into obligations that can be accepted, chased,
completed and reassigned — which a list of strings on a summary cannot be.
Its own job rather than part of transcription, so a meeting's summary appears
the moment it is read and is never held up by, or lost with, this pass.

`sweep_obligations` is the clock. In Phase 1 it moves states and reschedules
and tells nobody anything: `obligations_notify` is off, because the old
reply-watch path is still sending the reminders people rely on and two systems
nudging the same person about the same task is worse than either alone.

So this sweep's value right now is the log. It runs against real data and says
what the new engine *would* have done, which is the evidence Phase 2 needs.
"""

from __future__ import annotations

from typing import Any

import socketio
from redis.asyncio import Redis
from sqlalchemy import select

from toktok.config import get_settings
from toktok.core import obligations as machine
from toktok.core.announcements import spoken_alert_line
from toktok.core.money import OWED_BY_ME, format_amount
from toktok.db.models import Device, LedgerEntry, Obligation, User
from toktok.db.session import session_scope
from toktok.logging import get_logger
from toktok.modules.obligations.engine import Nudge, ObligationEngine
from toktok.providers.interfaces import PushProvider
from toktok.providers.registry import get_geocoding_provider, get_llm_provider, get_push_provider
from toktok.realtime import presence
from toktok.realtime.broadcast import broadcast_obligation_changed, broadcast_obligation_due
from toktok_worker.tasks.push import prune
from toktok_worker.tasks.spoken import Spoken, channel_for, send_spoken_push


def _emitter() -> socketio.AsyncRedisManager:
    """A write-only handle on the same Socket.IO bus the API serves.

    The worker has no HTTP server and no connected clients of its own. Going
    through the Redis manager is what lets it emit into a room whose sockets
    are attached to an entirely different process.
    """
    return socketio.AsyncRedisManager(get_settings().redis_url, write_only=True)


log = get_logger(__name__)


async def read_recording_obligations(ctx: dict[str, Any], recording_id: str) -> dict[str, Any]:
    """The action items of one recording, as obligations.

    Failure is logged and swallowed, like every other reading job here. A
    meeting whose action items were not tracked is a meeting with a summary,
    which is what the product did last week; a job that retried for ever
    because one transcript upset the name matching would be a queue that stops
    delivering everything else.
    """
    noted: list[tuple[str, str]] = []
    async with session_scope() as db:
        # With a geocoder, so a task that named a place arrives with
        # somewhere to fire rather than waiting for a card that no longer
        # exists. See `ObligationEngine._settle_place`.
        engine = ObligationEngine(db, get_llm_provider(), get_geocoding_provider())
        try:
            created = await engine.read_recording(recording_id)
            # Captured inside the session: the rows are detached once it
            # closes, and reading an attribute off a detached instance raises
            # rather than returning a stale value.
            added = [row.id for row in created]
        except Exception as exc:
            log.warning(
                "obligation.recording_failed",
                recording_id=recording_id,
                error=type(exc).__name__,
            )
            return {"ok": False, "error": type(exc).__name__}

        # Its own try, for the reason the two readings are separate methods: a
        # debt whose amount could not be read must not cost the meeting its
        # action items, which are already written and committed by now.
        try:
            await engine.read_money(recording_id)
            noted.extend((entry.owner_id, _noted_line(entry)) for entry in engine.noted_money)
        except Exception as exc:
            log.warning(
                "ledger.recording_failed",
                recording_id=recording_id,
                error=type(exc).__name__,
            )

    # After the transaction, for the reason `_deliver` documents: the rows are
    # committed and the locks released before any network call.
    announced = await announce_added(ctx, added)
    told = await announce_money(ctx, noted)
    return {"ok": True, "created": len(added), "noted": told, **announced}


async def announce_added(ctx: dict[str, Any], obligation_ids: list[str]) -> dict[str, int]:
    """Tell people about tasks that appeared without them asking.

    ## Why this exists at all

    The engine has been creating tasks from chat messages for weeks and
    "notifies nobody" was written into the code as a deliberate first phase.
    It was the right way to start and it is the wrong way to live: the first
    a person hears of an automatic task is the reminder firing, which is the
    worst possible introduction — an interruption about work they do not
    remember agreeing to, with no way to tell whether the product or their
    own memory is at fault.

    So acting without asking comes with saying so. That is the trade that
    makes it acceptable, and it is the half that was missing rather than a
    nicety on top.

    ## One message per batch, not per task

    A meeting with four action items sends one notification saying four, not
    four saying one. The rate is then the rate at which somebody records
    meetings and sends messages, which is a rate they have already accepted
    notifications at — where per-task would make a long meeting a burst.

    ## What it deliberately does not do

    Nothing insistent. This arrives on the ordinary obligation channel and
    never the alarm: a task appearing is information, and the nudges it will
    later produce are the interruption. It also respects the same
    `notify_obligations` switch the nudges do, because somebody who turned
    task notifications off did not mean "except the ones about tasks you made
    yourself".

    Best effort, nothing retried, like every other delivery here. The row is
    already written; a notification that failed to send is a task the person
    finds in their list, which is the old behaviour rather than a new
    failure.
    """
    if not obligation_ids:
        return {"announced": 0}

    async with session_scope() as db:
        rows = (
            await db.execute(
                select(
                    Obligation.id,
                    Obligation.owner_id,
                    Obligation.task,
                    Obligation.state,
                    User.notify_obligations,
                    Obligation.auto_created_at,
                )
                .join(User, User.id == Obligation.owner_id)
                .where(
                    Obligation.id.in_(obligation_ids),
                    Obligation.deleted_at.is_(None),
                )
            )
        ).all()

    # Two audiences for one batch, and conflating them was the bug.
    #
    # `by_owner` is everything created, because every list showing this
    # person's tasks is now stale whatever kind of row it is. `to_announce`
    # is only the rows nobody was asked about, because a *notification* about
    # a suggestion is a notification asking somebody to come and fill in a
    # form.
    #
    # The filter used to sit in the query above and so applied to both. A
    # task from a recording arrives `suggested` — deliberately, since only
    # the person can choose its place — so it was excluded from the socket
    # event as well, and the Notes tab did not know it existed until
    # somebody pulled to refresh. Chat-sourced tasks hid it: those are
    # created live, so they passed the filter.
    by_owner: dict[str, list[tuple[str, str, str]]] = {}
    # The task and its state, because the two kinds of row need different
    # sentences and different destinations. "Added to your tasks" is a claim
    # of ownership, and a row waiting on somebody's Accept is not theirs yet
    # — nor is it in Today, which is where this used to send them.
    to_announce: dict[str, list[tuple[str, str]]] = {}
    wants: dict[str, bool] = {}
    for obligation_id, owner_id, task, state, notify, auto_at in rows:
        by_owner.setdefault(owner_id, []).append((obligation_id, task, state))
        if auto_at is not None:
            to_announce.setdefault(owner_id, []).append((task, state))
        wants[owner_id] = notify is not False

    emitter = _emitter()
    push = get_push_provider()
    redis: Redis = ctx["redis"]
    announced = 0
    skipped = 0

    for owner_id, added in by_owner.items():
        for obligation_id, _task, state in added:
            try:
                # Free, and not a notification: every list showing this
                # person's tasks is now stale, including the one they may be
                # looking at. Sent whatever their notification switch says —
                # a stale screen is not a nag.
                await broadcast_obligation_changed(
                    emitter,
                    user_ids=[owner_id],
                    obligation_id=obligation_id,
                    change="created",
                    state=state,
                )
            except Exception as exc:
                log.warning(
                    "obligation.added_socket_failed",
                    obligation_id=obligation_id,
                    error=type(exc).__name__,
                )

        announceable = to_announce.get(owner_id, [])
        if not announceable:
            # Nothing here was created automatically — somebody typed it, and
            # telling them about their own typing is noise. The screen has
            # been told either way by the events above.
            continue
        if not wants.get(owner_id, True):
            skipped += 1
            continue
        if await presence.is_online(redis, owner_id):
            # Already told, by the events above, on the screen they are
            # looking at. A notification on top of that is where an assistant
            # becomes an irritation — the same rule `_push_nudge` follows.
            continue

        try:
            await _push_added(push, owner_id, announceable)
            announced += 1
        except Exception as exc:
            log.warning(
                "obligation.added_push_failed",
                user_id=owner_id,
                error=type(exc).__name__,
            )

    log.info(
        "obligation.announced",
        people=len(by_owner),
        tasks=len(rows),
        announced=announced,
        skipped=skipped,
    )
    return {"announced": announced}


def _noted_line(entry: LedgerEntry) -> str:
    """ "Hari owes you \u20b92,000" — the whole of what the notification says.

    Phrased on the server, like every other sentence about a direction. One
    wrong rendering of this is somebody chasing a friend for money they
    themselves owe.
    """
    shown = format_amount(entry.amount_minor, entry.currency)
    who = entry.counterparty_text or "Someone"
    if entry.direction == OWED_BY_ME:
        return f"You owe {who} {shown}"
    return f"{who} owes you {shown}"


async def announce_money(ctx: dict[str, Any], noted: list[tuple[str, str]]) -> int:
    """Tell somebody a debt went into their ledger.

    This notification *is* the confirmation. It is the whole reason money
    entries are allowed to be created without being asked about: the agreed
    design is "Noted: Hari owes you \u20b92,000 \u00b7 tap to undo", so the
    person sees every row the moment it appears and reversing a wrong one
    costs one tap.

    Which means it is sent whether or not they are looking at the app —
    unlike a task announcement, which is skipped for somebody already on
    screen. A ledger entry is not a nudge about work; it is a claim about
    money, and the claim has to reach them. Somebody with the app open is
    told twice, once in the list and once in the shade, and that is the right
    trade for the one table where a silent wrong row is unacceptable.

    Still behind the notification switch, because an announcement nobody
    asked for is an announcement, and the row is in the ledger either way.
    """
    if not noted:
        return 0

    push = get_push_provider()
    sent = 0
    for user_id, line in noted:
        try:
            async with session_scope() as db:
                tokens = list(
                    (
                        await db.scalars(select(Device.push_token).where(Device.user_id == user_id))
                    ).all()
                )
                quiet = await db.scalar(select(User.notify_push).where(User.id == user_id))
                wants = await db.scalar(select(User.notify_obligations).where(User.id == user_id))
            if not tokens or quiet is False or wants is False:
                continue
            result = await push.send(
                tokens=tokens,
                title="Noted",
                # The sentence itself, so it is checkable at a glance in the
                # shade without opening anything. "1 ledger entry added"
                # would make somebody open the app to find out whether they
                # needed to care.
                body=f"{line} \u00b7 tap to undo",
                data={
                    "type": "ledger_added",
                    "view": "ledger",
                    "categoryId": OBLIGATION_CATEGORY,
                },
                channel=OBLIGATION_CHANNEL,
                # Not tagged per person: two debts noted from one meeting are
                # two different claims, and collapsing them into one entry in
                # the shade would hide the second.
            )
            await prune(result.invalid_tokens)
            sent += 1
        except Exception as exc:
            log.warning("ledger.push_failed", user_id=user_id, error=type(exc).__name__)

    log.info("ledger.announced", entries=len(noted), sent=sent)
    return sent


async def _push_added(provider: PushProvider, user_id: str, tasks: list[tuple[str, str]]) -> None:
    """One notification naming what was added, or what is waiting to be.

    The task itself when there is one, because the words are what let somebody
    decide in the shade whether this is right — "Added: send the deck" is
    checkable at a glance, and "1 task added" makes them open the app to find
    out whether they need to.

    Tagged per person rather than per task, so a second batch replaces the
    first rather than stacking. Somebody who recorded two meetings wants to
    know what the product thinks they owe, not to scroll a history of
    additions.

    ## Two sentences, because there are two kinds of row

    A task heard about *you* in your own recording is yours: "Added to your
    tasks" is true, and Today is where it will be.

    A task heard about you in somebody *else's* recording is not yours yet.
    It is waiting on your Accept and chasing nobody, so the notification has
    to ask rather than inform — and it has to open a view the row is actually
    in. This sent everybody to Today, which an unanswered row is deliberately
    absent from: the one notification whose whole purpose was to get an
    answer led to a list without the question in it.

    This is also the *only* notification such a row ever produces. Nothing
    nudges it, nothing escalates it; if it is ignored it stays quiet for ever.
    That is the deal — one ask, no chasing — and it is why the ask has to land
    somewhere useful.
    """
    async with session_scope() as db:
        tokens = list(
            (await db.scalars(select(Device.push_token).where(Device.user_id == user_id))).all()
        )
        quiet = await db.scalar(select(User.notify_push).where(User.id == user_id))

    if not tokens or quiet is False:
        return

    words = [task for task, _state in tasks]
    body = words[0] if len(words) == 1 else "\n".join(f"\u2022 {task}" for task in words[:4])
    if len(words) > 4:
        body += f"\n\u2022 and {len(words) - 4} more"

    # Any unanswered row in the batch decides it. Mixed batches are rare — a
    # person is usually either the recorder or the one named — and when they
    # happen, asking is the safer of the two sentences: it is true of part of
    # the batch and merely under-claims about the rest.
    asking = any(state in machine.PROPOSED for _task, state in tasks)
    if asking:
        title = "Needs your answer" if len(words) == 1 else f"{len(words)} tasks need your answer"
    else:
        title = "Added to your tasks" if len(words) == 1 else f"{len(words)} tasks added"

    result = await provider.send(
        tokens=tokens,
        title=title,
        body=body,
        data={
            "type": "obligation_added",
            # Opens the list rather than one row: the person is deciding about
            # a batch, and Accept, "Not mine" and the undo are all on the rows
            # there. Mine rather than Today for anything unanswered, because
            # Today holds what needs you now and an unanswered row is not in
            # it.
            "view": "mine" if asking else "today",
            "categoryId": OBLIGATION_CATEGORY,
        },
        channel=OBLIGATION_CHANNEL,
        tag=f"added:{user_id}",
    )
    await prune(result.invalid_tokens)


async def sweep_obligations(ctx: dict[str, Any]) -> dict[str, int]:
    """Everything the passage of time has changed, and everybody it concerns.

    Runs every five minutes rather than every minute. The reminder sweep needs
    the minute because a reminder set for 10:00 arriving at 10:05 is late; the
    smallest interval in this policy is fifteen minutes, so a minute of
    resolution would be four-fifths of the work done for nothing.

    Two phases, and the split is the point. The sweep decides inside a
    transaction and returns what to say; delivery happens after it, with the
    rows committed and the locks released. A push vendor taking four seconds
    must not be four seconds during which nobody can read their own list.
    """
    settings = get_settings()
    async with session_scope() as db:
        counts, nudges = await ObligationEngine(db, get_llm_provider()).sweep(settings=settings)

    delivered: dict[str, int] = {}
    if nudges:
        delivered = await _deliver(nudges, ctx)

    if any(counts.values()) or delivered:
        log.info(
            "obligation.swept",
            notify=settings.obligations_notify,
            **counts,
            **delivered,
        )
    return {**counts, **delivered}


# The Android channel obligations arrive on. A notch below reminders: a
# reminder is a moment the person asked to be interrupted at, an obligation
# nudge is the assistant forming an opinion about their work. Giving both MAX
# importance is how an assistant becomes the thing people turn off.
#
# Must match `CHANNELS.obligation` in apps/mobile/lib/alarms.ts. A channel name
# the device does not know falls back to a silent default, so these two strings
# have to agree across the two codebases.
OBLIGATION_CHANNEL = "obligations-v1"

# The category carrying Done and Snooze for an obligation. Same caveat as the
# reminder one: proven on locally scheduled notifications, unverified on a
# remote payload — see `REMINDER_CATEGORY` in tasks/reminders.py.
OBLIGATION_CATEGORY = "obligation-actions-v1"

# Where an insistent task arrives instead.
#
# The reminder channel, which carries sixty seconds of alarm at
# `IMPORTANCE_MAX` — the same one a reminder the person set themselves uses,
# and the closest thing to "nag with the native alarm" that is actually
# reliable.
#
# ## Why not the native ringer
#
# It was asked for, and the honest answer is that the mechanism it needs has
# just been measured failing. Starting the native alarm from a push requires a
# data-only message, and those are dropped by Samsung's battery manager for a
# sleeping app *and* demoted by Firebase's own rule about high-priority
# messages that never produce a visible notification. That is what made spoken
# announcements silent for three days.
#
# A `notification` push on a loud channel goes through the path that is
# proven: the system draws it and plays the channel's sound whether or not any
# of this app can run. It is one sixty-second alarm rather than a loop the app
# controls, and the loop is supplied by the sweep coming round again — every
# five minutes for an important or medical task.
NAGGING_ALARM_CHANNEL = "reminders-v3"

#: What a nudge is titled, by why it is being sent. The title is the whole of
#: what most people read, so it says what has happened rather than naming the
#: product: "Due soon" is information, "Tok-Tok" is not.
_TITLES = {
    # Named, and in the second person, because the generic version said
    # nothing: "Waiting on you" on a phone at six in the evening does not
    # say who is waiting or what for, so it reads as the product nagging
    # rather than as a person waiting. The name is the whole content.
    #
    # `_title` substitutes the asker, and falls back to this when there is
    # nobody to name.
    "awaiting_response": "Someone is waiting for your reply",
    # The other side of the same fifteen minutes. Told to the asker every
    # time rather than once at a cap — see the sweep.
    "still_waiting": "No reply yet",
    "deadline_approaching": "Due soon",
    "deadline_passed": "Overdue",
    "escalation": "No response yet",
    # A place or a time trigger has fired and this is the repeating chase.
    # Second person and present tense, because unlike every other title here
    # it is about something to do *now*, where the person already is.
    "nagging": "You should do this now",
}


def _title(nudge: Nudge) -> str:
    if nudge.role == "waiting":
        # Addressed to the person who is owed it, so the subject is the other
        # person rather than the task.
        who = nudge.counterparty or "Someone"
        if nudge.reason == "escalation":
            return f"{who} has not replied"
        if nudge.reason == "still_waiting":
            # "No reply from Hari yet". Said plainly, because the asker is
            # not being asked to do anything — they are being kept informed,
            # and the only thing they need is the name.
            return f"No reply from {who} yet"
        return f"Waiting on {who}"
    if nudge.reason == "awaiting_response":
        # "Hari is waiting for your reply". The name is what makes this a
        # message from a person rather than from an app; the task itself is
        # the body, which is where "about the project" comes from.
        asker = nudge.counterparty
        return f"{asker} is waiting for your reply" if asker else _TITLES["awaiting_response"]
    if nudge.reason == "nagging" and nudge.place_label:
        # Why it went off, in the line a person actually reads.
        #
        # "You should do this now" is true of every chase and says nothing
        # about what caused this one. A place reminder that fired at the
        # wrong place then looks exactly like one that fired at the right
        # place for a task somebody had forgotten about — and the fence can
        # be wrong: it is a circle around a geocoded point, 800 m across for
        # a locality, and it has been known to fire twice 52 seconds apart.
        #
        # Naming the place makes a wrong trigger obvious at a glance, which
        # is worth more than the two words of brevity it costs.
        return f"You're near {nudge.place_label}"
    return _TITLES.get(nudge.reason, "Tok-Tok")


def _channel_for(nudge: Nudge) -> str:
    """Which channel this nudge arrives on, and therefore how loud it is.

    Only a firing task gets the alarm, and only an insistent one. Everything
    else — a deadline approaching, an escalation, a nudge for an unanswered
    question — is information rather than an interruption, and putting any of
    it on sixty seconds of alarm would teach somebody to turn the channel off.
    """
    if nudge.reason != "nagging":
        return OBLIGATION_CHANNEL
    return (
        NAGGING_ALARM_CHANNEL
        if nudge.importance in ("important", "medical")
        else OBLIGATION_CHANNEL
    )


def _body(nudge: Nudge) -> str:
    """The task, and when it is due, in that order.

    The task first because it is what identifies the thing; the deadline second
    because a person who recognises the task already knows roughly when it is.
    A notification body is read in about a second and the first few words are
    all of it.
    """
    if nudge.deadline_at is None:
        return nudge.task
    return f"{nudge.task} - {nudge.deadline_label}"


async def _deliver(nudges: list[Nudge], ctx: dict[str, Any]) -> dict[str, int]:
    """Send each nudge, in app and on the phone.

    Outside the sweep's transaction, deliberately: the rows are committed and
    the locks released before any network call, so a slow push vendor cannot
    hold obligations that requests are waiting to read. The same arrangement
    the reminder sweep uses, and the same reason.

    Everything here is best effort and nothing here is retried. A nudge that
    failed to send has already been recorded as sent — `reminder_count` moved
    and `next_reminder_at` was rescheduled inside the transaction — and the
    alternative is a sweep that redelivers the same nudge to everybody who did
    receive it the first time. The next scheduled nudge is the recovery.
    """
    sent = 0
    skipped = 0
    failed = 0

    emitter = _emitter()
    push = get_push_provider()
    redis: Redis = ctx["redis"]

    for nudge in nudges:
        if not nudge.notify_obligations:
            # Their decision, made in settings. Not a failure and not worth a
            # warning; counted so the log can say why a quiet sweep was quiet.
            skipped += 1
            continue

        try:
            await broadcast_obligation_due(
                emitter,
                user_id=nudge.user_id,
                obligation_id=nudge.obligation_id,
                kind=nudge.kind,
                state=nudge.state,
                task=nudge.task,
                deadline_at=nudge.deadline_at,
                deadline_label=nudge.deadline_label,
                role=nudge.role,
                reason=nudge.reason,
                counterparty=nudge.counterparty,
                # The sentence to read out, for a phone with the app open.
                #
                # Carried on the event rather than built on the device for the
                # same reason the push carries it: the wording and the
                # language are the server's, so a phone and a tab cannot
                # disagree about what this task is called — and the device's
                # only job is to say it.
                line=spoken_alert_line(
                    what=nudge.task,
                    kind="waiting" if nudge.role == "waiting" else "task",
                    language=nudge.language,
                    who=nudge.counterparty,
                    # Only for a chase that a place started. A deadline
                    # reminder about a task that happens to have a place
                    # should not claim the place is why it rang.
                    where=nudge.place_label if nudge.reason == "nagging" else None,
                ),
                language=nudge.language,
            )
        except Exception as exc:
            # An unreachable socket bus must not stop the push half, and must
            # not stop the rest of the batch.
            log.warning(
                "obligation.socket_failed",
                obligation_id=nudge.obligation_id,
                error=type(exc).__name__,
            )

        try:
            await _push_nudge(push, redis, nudge)
            sent += 1
        except Exception as exc:
            failed += 1
            log.warning(
                "obligation.push_failed",
                obligation_id=nudge.obligation_id,
                error=type(exc).__name__,
            )

    return {"sent": sent, "skipped": skipped, "failed": failed}


async def _push_nudge(provider: PushProvider, redis: Redis, nudge: Nudge) -> None:
    """Push to this person's devices, and only when they are not looking.

    Somebody with the app open has already been told: the socket event above
    put it on screen. A system notification arriving on top of that is the
    point at which an assistant becomes an irritation.

    `tag` is the obligation's id, so a row nudged twice — once as due soon,
    once as overdue — leaves one entry in the shade rather than two. Android
    replaces a notification sharing a tag; the second one is the current state
    of the same thing, not a new fact.

    Tokens the provider reports as permanently invalid are deleted, for the
    reason `prune` documents: a device that was uninstalled will never accept
    another notification, and keeping its token means paying for a call that
    cannot succeed on every future nudge.
    """
    if await presence.is_online(redis, nudge.user_id):
        return

    async with session_scope() as db:
        devices = (
            await db.execute(
                select(Device.push_token, Device.speaks_natively).where(
                    Device.user_id == nudge.user_id
                )
            )
        ).all()
        # Their own switch, checked here as well as in the sweep. The sweep
        # read it when the batch was resolved; a person who turned push off in
        # the seconds since should not be the last one to find out.
        quiet = await db.scalar(select(User.notify_push).where(User.id == nudge.user_id))

    tokens = [token for token, _ in devices]
    if not tokens or quiet is False:
        # No registered device, or push declined. The socket event is the whole
        # of delivery for this person, which is the normal case on web.
        return

    channel = _channel_for(nudge)
    data = {
        "type": "obligation",
        "obligation_id": nudge.obligation_id,
        "role": nudge.role,
        "reason": nudge.reason,
        "categoryId": OBLIGATION_CATEGORY,
    }

    # Whether this one is read aloud.
    #
    # Two conditions, and the second is the interesting one.
    #
    # **Their switch**, because "say things out loud" is one preference and
    # not one per feature.
    #
    # **Only on the ordinary channel.** An insistent task — important or
    # medical — is pushed to the reminder channel, which carries sixty
    # seconds of alarm, and that alarm *is* its audibility: it is what wakes
    # somebody at three in the morning about medication. Speaking over it is
    # noise, and ducking it to speak would trade a guarantee for a sentence.
    # So the loud ones keep the alarm and the ordinary ones get the voice,
    # which is also the split that matches what each is for.
    line = (
        spoken_alert_line(
            what=nudge.task,
            kind="waiting" if nudge.role == "waiting" else "task",
            language=nudge.language,
            who=nudge.counterparty,
            where=nudge.place_label if nudge.reason == "nagging" else None,
        )
        # Their switch and their language came with the nudge: the sweep
        # resolved every recipient's preferences in one query, so there is
        # nothing to look up here.
        if nudge.speak_aloud and channel == OBLIGATION_CHANNEL
        else ""
    )

    invalid: list[str] = []
    # Split by what each phone can do, as the message path does: a phone that
    # will speak the line gets the chime, so the words do not arrive twice.
    for speaks in (False, True):
        theirs = [token for token, natively in devices if bool(natively) is speaks]
        if not theirs:
            continue
        speaking = speaks and bool(line)
        result = await provider.send(
            tokens=theirs,
            title=_title(nudge),
            body=_body(nudge),
            data=data,
            channel=channel_for(speaks=speaking, audible_channel=channel),
            tag=nudge.obligation_id,
        )
        invalid.extend(result.invalid_tokens)

        if speaking:
            # On top of a notification that is already audible, never instead
            # of one. See `send_spoken_push` for why this message cannot be
            # depended on and why its failures cost nothing.
            spoke = await send_spoken_push(
                provider,
                tokens=theirs,
                spoken=Spoken(line=line, language=nudge.language, clip=None),
                data=data,
            )
            log.info(
                "obligation.spoken",
                obligation_id=nudge.obligation_id,
                devices=len(theirs),
                delivered=spoke,
            )

    await prune(invalid)

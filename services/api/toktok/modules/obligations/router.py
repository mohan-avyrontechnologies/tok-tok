"""Obligations module — two questions, and four ways to correct an answer.

The listing takes a `role` rather than offering a view per state, because
there are only two questions a person actually has: what do I owe, and what
am I owed. The second one is the one the old reminder model could not express
at all — a reminder belongs to one person and has no assigner, so "has B
started the thing I asked for" had nowhere to be answered.

Every write here is a person overruling the model. That is deliberate: a
system that reads intent out of chat will sometimes be wrong, and the repair
has to be one tap rather than a support conversation. Which is why `complete`
is open to either party — the person waiting often learns it is done before
the person who did it gets round to saying so.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated

import socketio
from fastapi import APIRouter, Depends, Query, status

from toktok.api.deps import CurrentUserId, DbSession, SettingsDep, SioDep
from toktok.core import obligations as machine
from toktok.core.autonomy import can_undo
from toktok.core.errors import ValidationError
from toktok.core.ids import new_id
from toktok.core.reminders import resolve_zone, to_utc
from toktok.db.models import Obligation
from toktok.jobs import ANNOUNCE_OBLIGATION_DONE, enqueue
from toktok.modules.obligations.schemas import (
    ClearedResponse,
    ConfirmTaskRequest,
    CrossingRequest,
    CrossingResponse,
    FenceListResponse,
    HandOverRequest,
    ObligationEventOut,
    ObligationListResponse,
    ObligationOut,
    ObligationViewsResponse,
    PersonItCouldBe,
    ReassignRequest,
    SnoozeRequest,
    TypedTaskRequest,
    UpdateObligationRequest,
    ViewItem,
    WhoItCouldBeResponse,
    label_for,
)
from toktok.modules.obligations.service import ObligationService
from toktok.modules.reminders.service import ReminderService
from toktok.providers.interfaces import LlmProvider
from toktok.providers.registry import get_llm_provider
from toktok.realtime.broadcast import broadcast_obligation_changed
from toktok.realtime.events import ObligationChange

router = APIRouter(prefix="/obligations", tags=["obligations"])

#: How far back `Done` reaches. Thirty days answers "what happened" without
#: turning the view into an archive nobody scrolls.
DONE_WINDOW = dt.timedelta(days=30)


def _service(db: DbSession) -> ObligationService:
    return ObligationService(db)


def _audience(obligation: Obligation, *, actor_id: str | None = None) -> list[str]:
    """Everybody with this obligation on a screen right now.

    The owner, whoever is waiting on it, the assigner if there was one, and
    whoever just acted — which is usually one of the first three but is not
    guaranteed to be: `complete` is deliberately open to either party, and a
    reassignment is performed by somebody who may be about to stop being
    involved.

    This is the difference from a reminder, which has exactly one audience. A
    completion that refreshed only the owner's list would leave the person
    waiting still chasing something already done.
    """
    people = [obligation.owner_id, *obligation.waiting_ids]
    if obligation.assigner_id:
        people.append(obligation.assigner_id)
    if actor_id:
        people.append(actor_id)
    return list(dict.fromkeys(people))


async def _changed(
    sio: socketio.AsyncServer,
    obligation: Obligation,
    change: ObligationChange,
    *,
    actor_id: str | None = None,
) -> None:
    """Tell every device showing this obligation that it moved.

    Not a notification and not behind `obligations_notify`: nothing buzzes
    because of it. This is the same contract `reminder:changed` has — a person
    who acts on their phone should not have to pull to refresh on the web.
    """
    await broadcast_obligation_changed(
        sio,
        user_ids=_audience(obligation, actor_id=actor_id),
        obligation_id=obligation.id,
        change=change,
        state=obligation.state,
    )


LlmDep = Annotated[LlmProvider, Depends(get_llm_provider)]
ServiceDep = Annotated[ObligationService, Depends(_service)]


def _reminders(db: DbSession, settings: SettingsDep, llm: LlmDep) -> ReminderService:
    """Only for its zone resolution and its buckets.

    The views merge self-set reminders in, and "which day is today" is
    already solved there — resolving it a second time here is how two
    screens end up disagreeing about an 11:30 PM deadline.
    """
    return ReminderService(db, settings, llm)


RemindersDep = Annotated[ReminderService, Depends(_reminders)]


def _out(obligation: Obligation, user_id: str) -> ObligationOut:
    """One obligation, as this reader sees it.

    `auto` and `undoable` are computed here because they are not columns.
    They were left at their schema defaults, so every response from this
    router said `auto: false, undoable: false` about rows that were both —
    the views got it right and these did not, which is two answers to one
    question depending on which endpoint you asked.

    `undoable` needs the reader, not just the row: an automatic task is
    undoable by whoever caused it, which for a task about somebody else is
    the person whose recording it came from rather than its owner. Same rule
    as `ObligationService.to_item`, and the service refuses the call on the
    same rule again.
    """
    out = ObligationOut.model_validate(obligation, from_attributes=True)
    out.state_label = label_for(out.state)
    out.auto = obligation.auto_created_at is not None
    out.undoable = (obligation.assigner_id or obligation.owner_id) == user_id and can_undo(
        auto_created=obligation.auto_created_at is not None,
        state=obligation.state,
        reminder_count=obligation.reminder_count,
    )
    return out


def _by_deadline(items: list[ViewItem]) -> list[ViewItem]:
    """Soonest first, undated last.

    An obligation with no deadline is not therefore unimportant — a question
    nobody has answered has no due date at all — so it sorts to the end
    rather than being dropped or treated as overdue.
    """
    last = dt.datetime.max.replace(tzinfo=dt.UTC)
    return sorted(
        items,
        key=lambda item: (item.deadline_at is None, item.deadline_at or last),
    )


@router.post(
    "",
    response_model=ObligationOut,
    status_code=status.HTTP_201_CREATED,
    summary="Write down a task",
)
async def write_down_a_task(
    body: TypedTaskRequest,
    service: ServiceDep,
    sio: SioDep,
    user_id: CurrentUserId,
) -> ObligationOut:
    """A task somebody typed, with no time and no place.

    There was nowhere to put one. The Notes box wrote *reminders*, and a
    reminder is built around a moment — so "Call the bank" came back as "When
    should I remind you about …?", which is the product asking for something
    the person did not have and no longer needs to supply. A recorded "I need
    to call the bank" had produced a plain open task all along; this is the
    typed half of the same rule.

    `auto=False`, deliberately. Nobody was acting on this person's behalf —
    they wrote it — so the row gets no "Added: …" line and no undo. "Undo"
    on something you just typed is the wrong word for it; Delete is the
    right one, and it is already on the row.
    """
    obligation = await service.create(
        kind="promise",
        owner_id=user_id,
        assigner_id=None,
        task=body.task,
        source_kind="typed",
        # Their own words are the evidence. There is no transcript to point
        # at and no model reading to justify, which is the whole difference
        # between this and everything else that reaches `create`.
        source_id=new_id(),
        evidence=body.task,
        importance=body.importance or "normal",
    )
    if obligation is None:
        # The duplicate guard. Typing the same thing twice in a row is far
        # more likely to be a double tap than a second task, and the guard
        # keys on (source, source_id, owner, task) — with a fresh
        # `source_id` per request this can only be reached by a retried
        # request, which is exactly when returning the existing row is right.
        raise ValidationError("That task already exists.")
    await _changed(sio, obligation, "created", actor_id=user_id)
    return _out(obligation, user_id)


@router.get("", response_model=ObligationListResponse, summary="What you owe, or are owed")
async def list_obligations(
    service: ServiceDep,
    user_id: CurrentUserId,
    role: Annotated[str, Query(pattern="^(mine|theirs|all)$")] = "mine",
    state: Annotated[list[str] | None, Query()] = None,
) -> ObligationListResponse:
    """`role=mine` is work you are on the hook for; `role=theirs` is work you
    are waiting on somebody else for.

    Unfiltered by state on purpose — a client showing "completed last week"
    next to "overdue" is a reasonable screen, and deciding that for them here
    would mean another query parameter to undo it.
    """
    rows = await service.list_for(user_id=user_id, role=role, states=state)
    return ObligationListResponse(obligations=[_out(row, user_id) for row in rows])


@router.get(
    "/views",
    response_model=ObligationViewsResponse,
    summary="Today, Mine, Theirs, Done",
)
async def obligation_views(
    service: ServiceDep,
    reminders: RemindersDep,
    user_id: CurrentUserId,
    timezone: Annotated[str | None, Query(max_length=64)] = None,
) -> ObligationViewsResponse:
    """Four views over two tables, which the reader should not have to know.

    Declared above `/{obligation_id}` on purpose: FastAPI matches in
    declaration order, and the other way round "views" is a perfectly good
    obligation id as far as the router is concerned.

    Self-set reminders join Today and Mine. The ones the old assist engine
    created do **not** — those have a `source_message_id`, they are the same
    commitments the obligation engine now records, and including both would
    show one promise twice under two different names. That filter is the
    whole reason this merge is safe to ship while the old path is still
    writing.
    """
    zone_name = await reminders.zone_for(user_id, timezone)
    zone = resolve_zone(zone_name)
    now = dt.datetime.now(dt.UTC)
    local_today = now.astimezone(zone).date()
    end_of_today = to_utc(
        dt.datetime.combine(local_today + dt.timedelta(days=1), dt.time(0, 0)), zone
    )

    views = await service.views(
        user_id=user_id,
        end_of_today=end_of_today,
        done_since=now - DONE_WINDOW,
    )

    # `legacy_only`, not `list_for`: as of item 7 stage 4b a reminder is
    # stored as an obligation, and those already arrive through `views`
    # above. Taking the union here would list one reminder twice on the same
    # screen, once as an obligation and once as a reminder, with different
    # actions wired to each. Stage 7 deletes this whole block with the table.
    everything = await reminders.legacy_only(user_id=user_id, include_done=True)
    own = [r for r in everything if r.source_message_id is None]
    for reminder in own:
        item = service.reminder_item(reminder)
        # Finished is finished, however it finished.
        #
        # This read `== "completed"` and sent everything else to Mine, so a
        # *cancelled* reminder was listed as outstanding work — which is how
        # two cancelled copies of "I have a call with Manoj" came to be
        # sitting under Mine. Obligations have always treated cancelled as
        # done; the two halves of one list now agree.
        if reminder.status in ("completed", "cancelled"):
            if (reminder.completed_at or reminder.due_at) >= now - DONE_WINDOW:
                views["done"].append(item)
            continue
        views["mine"].append(item)
        if reminder.due_at < end_of_today:
            views["today"].append(item)

    return ObligationViewsResponse(
        # Newest first, which is the opposite of every other view here and is
        # right for this one: a suggestion is about a conversation that just
        # happened, and the thing somebody wants to decide about is the
        # meeting they have only just left.
        suggested=list(reversed(views["suggested"])),
        today=_by_deadline(views["today"]),
        mine=_by_deadline(views["mine"]),
        theirs=_by_deadline(views["theirs"]),
        # Most recently finished first: Done is read to confirm something
        # happened, and that is nearly always the latest thing.
        done=list(reversed(_by_deadline(views["done"]))),
    )


# --- the literal paths, all of them, before anything parameterised -------
#
# FastAPI matches in declaration order, so `GET /{obligation_id}` declared
# above this point swallows every sibling whose path is one segment:
# "fences" becomes an obligation id, the lookup fails, and the phone gets
# `404 That no longer exists` for a list it asked for correctly.
#
# That is not hypothetical. `/fences` was declared below it and 404'd in
# production for two days, which is why place reminders never fired: the
# phone asked what to watch, was told the thing it asked about did not
# exist, and watched nothing. The docstring claimed the ordering was right.
#
# So they are grouped here, with the comment that makes the rule visible
# instead of relying on each new endpoint being added in the right place —
# and `test_obligation_views.py::TestTheRoutesDoNotCollide` walks the
# routing table and fails if any literal ends up shadowed again.
@router.get(
    "/fences",
    response_model=FenceListResponse,
    summary="Places this phone should watch",
)
async def list_fences(service: ServiceDep, user_id: CurrentUserId) -> FenceListResponse:
    """The boundaries worth handing to Android's geofencing.

    Declared before `/{obligation_id}` so the matcher cannot read "fences" as
    an obligation id.

    Computed on the server rather than assembled on the phone, because the
    join is tasks-to-places and the phone has the tasks in five separate
    lists. It would have to filter on state, filter on trigger, group by
    place, and then look each place up — four chances to disagree with the
    server about which fences exist, on the one decision where disagreeing
    means a reminder that never fires.

    An empty list is a normal answer and means "watch nothing": every place
    reminder has been done, or none was ever set.
    """
    return FenceListResponse(fences=await service.fences(user_id=user_id))


@router.post(
    "/crossings",
    response_model=CrossingResponse,
    summary="This phone arrived somewhere, or left",
)
async def report_crossing(
    body: CrossingRequest,
    service: ServiceDep,
    sio: SioDep,
    user_id: CurrentUserId,
) -> CrossingResponse:
    """Start chasing whatever was waiting for this door.

    Declared before `/{obligation_id}/...` so the path matcher cannot read
    "crossings" as an obligation id.

    The phone reports a conclusion, not a position. It already decided that a
    boundary was crossed — Android's own geofencing decided it, and
    `place-fence-task.ts` reported it — and this decides what that means for the person's tasks.
    No coordinate is sent, which is what keeps place reminders outside the
    consent that location history needs.

    Idempotent in the way that matters: a phone that reports the same arrival
    twice finds the task already `nagging` the second time, and `triggered`
    from `nagging` restarts the episode rather than stacking a second one.
    """
    started = await service.crossed(
        user_id=user_id,
        place_id=body.place_id,
        crossing=body.crossing,
        initial=body.initial,
    )
    names = await service.names_for({user_id})
    # The place's own name, so a row that just fired can say where. Resolved
    # here for the same reason the views do it: the client's place list
    # excludes mentioned places, and this is exactly the moment one of them
    # matters.
    places = await service.place_labels({body.place_id})
    for obligation in started:
        await _changed(sio, obligation, "triggered", actor_id=None)
    return CrossingResponse(
        started=[
            service.to_item(obligation, user_id=user_id, names=names, places=places)
            for obligation in started
        ]
    )


@router.post(
    "/clear-done",
    response_model=ClearedResponse,
    summary="Clear everything finished",
)
async def clear_done(
    service: ServiceDep,
    reminders: RemindersDep,
    user_id: CurrentUserId,
    timezone: str | None = None,
) -> ClearedResponse:
    """Delete every finished task and reminder the Done view is showing.

    Declared before `/{obligation_id}/...` so the matcher cannot read
    "clear-done" as an obligation id.

    Both kinds, because Done is one list of both and a button that cleared
    half of it would be worse than no button. Scoped to the same window the
    view uses: clearing rows older than that would delete things nobody can
    see, which is the one way a "clear what is on screen" button becomes
    alarming.
    """
    since = dt.datetime.now(dt.UTC) - DONE_WINDOW
    tasks = await service.delete_finished(user_id=user_id, since=since)
    reminded = await reminders.delete_finished(user_id=user_id, since=since)
    return ClearedResponse(cleared=tasks + reminded)


@router.get(
    "/{obligation_id}",
    response_model=ObligationOut,
    summary="One obligation, with its history",
)
async def get_obligation(
    obligation_id: str, service: ServiceDep, user_id: CurrentUserId
) -> ObligationOut:
    """The detail view carries the event log.

    "Why am I being reminded about this" has to be answerable, and the answer
    is the quoted sentence that created it plus every move since.
    """
    obligation = await service.for_user(user_id=user_id, obligation_id=obligation_id)
    out = _out(obligation, user_id)
    # Both names, not just the other party's: the detail view says "A asked B"
    # and the reader is one of them, so which one they are is context rather
    # than something to leave them to work out.
    names = await service.names_for({obligation.owner_id, obligation.assigner_id or ""})
    out.owner_name = names.get(obligation.owner_id)
    out.assigner_name = names.get(obligation.assigner_id or "")
    out.events = [
        ObligationEventOut.model_validate(event, from_attributes=True)
        for event in await service.events_for(obligation_id)
    ]
    return out


@router.patch(
    "/{obligation_id}",
    response_model=ObligationOut,
    summary="Fix what was read wrong",
)
async def update_obligation(
    obligation_id: str,
    body: UpdateObligationRequest,
    service: ServiceDep,
    sio: SioDep,
    user_id: CurrentUserId,
) -> ObligationOut:
    """Edit the task or the deadline.

    The model will be wrong sometimes, and this is the cheapest possible
    correction — also the best training signal available, since a human has
    just said what the right answer was.

    `exclude_unset` so clearing a deadline and leaving it alone are different
    requests: `{"deadline_at": null}` removes a date the model invented,
    while omitting the key keeps whatever is there.
    """
    obligation = await service.update(
        user_id=user_id,
        obligation_id=obligation_id,
        fields=body.model_dump(exclude_unset=True),
    )
    await _changed(sio, obligation, "updated", actor_id=user_id)
    return _out(obligation, user_id)


@router.post(
    "/{obligation_id}/confirm",
    response_model=ObligationOut,
    summary="Yes, this is a real task",
)
async def confirm_task(
    obligation_id: str,
    service: ServiceDep,
    sio: SioDep,
    user_id: CurrentUserId,
    # Genuinely optional, which the schema's docstring has claimed all along
    # and the signature did not deliver: with no default, a bare tap sending
    # no body at all was a 422 reading "body: field required". Every client
    # we ship sends `{}`, so nothing was broken — but confirming with nothing
    # attached is the common case, and it should not depend on a client
    # remembering to send an empty object. Last in the signature because a
    # parameter with a default cannot precede one without.
    body: ConfirmTaskRequest | None = None,
) -> ObligationOut:
    """Turn a suggestion into something that can remind you.

    This is the gate. Everything the agent finds in a recording arrives as a
    suggestion and nothing happens to it until this is called — see
    `core/obligations.py` for why `suggested` is neither live nor terminal.

    Corrections ride along in the same request. "Yes, and remind me when I
    get home" is one decision, and splitting it into an edit and a
    confirmation would leave a window in which a confirmed task has a trigger
    nobody set yet.

    Confirming does not start the reminding. It makes the task real; the
    trigger decides when it speaks up.
    """
    obligation = await service.confirm(
        user_id=user_id,
        obligation_id=obligation_id,
        fields=body.model_dump(exclude_unset=True) if body else {},
    )
    await _changed(sio, obligation, "confirmed", actor_id=user_id)
    return _out(obligation, user_id)


@router.post(
    "/{obligation_id}/undo",
    response_model=ObligationOut,
    summary="No, I did not ask for that",
)
async def undo_task(
    obligation_id: str, service: ServiceDep, sio: SioDep, user_id: CurrentUserId
) -> ObligationOut:
    """Reverse a task that appeared on its own.

    The other half of acting without asking. The product may create a task
    out of something somebody said, which means it may create the wrong one —
    and what makes that acceptable is not a better model, it is that being
    wrong costs one tap and the person can see the button.

    Separate from `dismiss`, which refuses anything that is not a
    `suggestion`, because the two guard different things: a suggestion has
    never acted, and this has. Both land the row on `dismissed`, which keeps
    "what did the assistant get wrong" one countable thing rather than two.
    """
    obligation = await service.undo(user_id=user_id, obligation_id=obligation_id)
    await _changed(sio, obligation, "dismissed", actor_id=user_id)
    return _out(obligation, user_id)


@router.post(
    "/{obligation_id}/dismiss",
    response_model=ObligationOut,
    summary="No, this was not a task",
)
async def dismiss_task(
    obligation_id: str, service: ServiceDep, sio: SioDep, user_id: CurrentUserId
) -> ObligationOut:
    """Throw away a suggestion the agent should not have made.

    Not a cancellation and never a completion. The distinction is in the
    state, so "what did I finish" and "what did the agent get wrong" remain
    different questions — and so a dismissed suggestion can never inflate
    somebody's own record of what they got done.
    """
    obligation = await service.dismiss(user_id=user_id, obligation_id=obligation_id)
    await _changed(sio, obligation, "dismissed", actor_id=user_id)
    return _out(obligation, user_id)


@router.post(
    "/{obligation_id}/delete",
    response_model=ObligationOut,
    summary="Take it off the list",
)
async def delete_obligation(
    obligation_id: str, service: ServiceDep, sio: SioDep, user_id: CurrentUserId
) -> ObligationOut:
    """Gone from every view, and never reminds anybody again.

    `POST .../delete` rather than `DELETE .../{id}`, which reads oddly and is
    deliberate. `DELETE /v1/reminders/{id}` already exists and means
    *cancel* — a shape I would not choose now, and one that clients in the
    field are calling. Making the two kinds of row use the same verb for the
    same act matters more here than matching the method to the noun, because
    the Notes list is one list of both and a reader of this code should not
    have to remember which half is which.

    The row survives: the event log points at it, the uniqueness guard needs
    it to refuse a duplicate, and a completed task is a fact about what
    somebody did.
    """
    obligation = await service.delete(user_id=user_id, obligation_id=obligation_id)
    await _changed(sio, obligation, "deleted", actor_id=user_id)
    return _out(obligation, user_id)


@router.get(
    "/{obligation_id}/who",
    response_model=WhoItCouldBeResponse,
    summary="Which of them did you mean",
)
async def who_it_could_be(
    obligation_id: str,
    service: ServiceDep,
    user_id: CurrentUserId,
) -> WhoItCouldBeResponse:
    """The people a shared name might have meant, for a row still asking.

    Resolved now rather than when the row was written, which is the whole
    reason no shortlist is stored. Between the recording and this request
    somebody may have been added to contacts, given an alias, or had their
    surname filled in — and any one of those is exactly the thing that turns
    an unanswerable question into an obvious one.
    """
    obligation, meant = await service.who_it_could_be(user_id=user_id, obligation_id=obligation_id)
    known = await service.nicknames_for(
        user_id=user_id, people=[one.candidate.target_id for one in meant.shortlist]
    )
    return WhoItCouldBeResponse(
        said=obligation.for_text or meant.said,
        reason=meant.reason,
        people=[
            PersonItCouldBe(
                user_id=one.candidate.target_id,
                display_name=one.candidate.display_name,
                full_name=one.candidate.label,
                known_as=known.get(one.candidate.target_id),
                confidence=round(one.confidence, 3),
            )
            for one in meant.shortlist
        ],
    )


@router.post(
    "/{obligation_id}/who",
    response_model=ObligationOut,
    summary="This is who I meant",
)
async def hand_over(
    obligation_id: str,
    body: HandOverRequest,
    service: ServiceDep,
    sio: SioDep,
    user_id: CurrentUserId,
) -> ObligationOut:
    """Hand the task to the person who was meant.

    This is the tap the whole same-name feature exists for. Before it, the
    task sits with whoever said the sentence and chases nobody; after it, it
    is on the right person's list as something to accept.

    Note what it does *not* do: it does not make the task live on their list.
    Picking the wrong Hari is still possible — these are two people with one
    name — so the hand-over goes through the same consent gate as everything
    else, and the cost of picking wrong is one tap on "Not mine" rather than
    a task somebody never agreed to.
    """
    obligation = await service.hand_over(
        user_id=user_id,
        obligation_id=obligation_id,
        to_user_id=body.user_id,
        remember=body.remember,
    )
    # Both of them: the asker's list loses a question, and the new owner's
    # gains a row. Telling only one leaves the other a refresh behind.
    await _changed(sio, obligation, "updated", actor_id=user_id)
    return _out(obligation, user_id)


@router.post(
    "/{obligation_id}/stop-asking",
    response_model=ObligationOut,
    summary="Never mind, I do not need this",
)
async def stop_asking(
    obligation_id: str,
    service: ServiceDep,
    sio: SioDep,
    user_id: CurrentUserId,
) -> ObligationOut:
    """The asker's way out of an unanswered question.

    One of the two exits the chase has — the other is the person replying,
    which any message from them does. Without this the only way to end it
    would be the person who is ignoring it choosing to stop ignoring it,
    which is not an exit at all.

    Theirs alone, and the permission check is the point rather than a
    formality: letting the awaited person call it off would make the nudging
    switchable off by whoever it is aimed at.
    """
    obligation = await service.stop_asking(user_id=user_id, obligation_id=obligation_id)
    await _changed(sio, obligation, "cancelled", actor_id=user_id)
    return _out(obligation, user_id)


@router.post("/{obligation_id}/complete", response_model=ObligationOut, summary="It is done")
async def complete_obligation(
    obligation_id: str, service: ServiceDep, sio: SioDep, user_id: CurrentUserId
) -> ObligationOut:
    """Either party may say so, and the log records which one did.

    For a repeat this ticks off one occurrence and the task stays live, so
    the broadcast has to say which of the two happened. A client told
    "completed" moves the row to Done, and a ticked-off repeat did not go
    there — it is due again next week.
    """
    obligation = await service.complete(user_id=user_id, obligation_id=obligation_id)
    still_live = obligation.state not in machine.TERMINAL
    await _changed(
        sio,
        obligation,
        "occurrence_completed" if still_live else "completed",
        actor_id=user_id,
    )
    # And the person who was waiting for it, on their phone.
    #
    # The broadcast above is screen freshness and nothing buzzes because of
    # it, which is right for everybody looking at a list and useless to the
    # person who asked for this and has the app closed. They were chased on
    # this row's behalf — told before the deadline and again when it passed —
    # so being told it is finished is the half that makes the rest bearable.
    #
    # Queued, and the job decides whether there is anyone to tell: it is
    # skipped when the person waiting is the one who just tapped Done. See
    # `ObligationEngine.done_nudge`.
    await enqueue(ANNOUNCE_OBLIGATION_DONE, obligation.id, user_id)
    return _out(obligation, user_id)


@router.post("/{obligation_id}/cancel", response_model=ObligationOut, summary="Never mind this one")
async def cancel_obligation(
    obligation_id: str, service: ServiceDep, sio: SioDep, user_id: CurrentUserId
) -> ObligationOut:
    """Dropped rather than finished — the distinction survives in the state,
    so a cancelled task is never counted as work delivered."""
    obligation = await service.cancel(user_id=user_id, obligation_id=obligation_id)
    await _changed(sio, obligation, "cancelled", actor_id=user_id)
    return _out(obligation, user_id)


@router.post("/{obligation_id}/snooze", response_model=ObligationOut, summary="Not right now")
async def snooze_obligation(
    obligation_id: str,
    body: SnoozeRequest,
    service: ServiceDep,
    sio: SioDep,
    user_id: CurrentUserId,
) -> ObligationOut:
    """Moves the next reminder and nothing else.

    The obligation is unchanged and still owed; somebody simply cannot deal
    with it this minute. Silencing it by marking it done would lose the task.
    """
    obligation = await service.snooze(
        user_id=user_id, obligation_id=obligation_id, minutes=body.minutes
    )
    await _changed(sio, obligation, "snoozed", actor_id=user_id)
    return _out(obligation, user_id)


@router.post("/{obligation_id}/pause", response_model=ObligationOut, summary="Hold a repeat")
async def pause_obligation(
    obligation_id: str, service: ServiceDep, sio: SioDep, user_id: CurrentUserId
) -> ObligationOut:
    """Stops a repeating task speaking, without losing it.

    Distinct from snooze, which is "not now" and expires by itself. This is
    "not until I say". The state is untouched — something promised comes
    back promised — so there is something to resume to.
    """
    obligation = await service.set_paused(user_id=user_id, obligation_id=obligation_id, paused=True)
    await _changed(sio, obligation, "paused", actor_id=user_id)
    return _out(obligation, user_id)


@router.post("/{obligation_id}/resume", response_model=ObligationOut, summary="Start it again")
async def resume_obligation(
    obligation_id: str, service: ServiceDep, sio: SioDep, user_id: CurrentUserId
) -> ObligationOut:
    """Picks up at the next real occurrence, not at every missed one.

    Somebody who held a daily task for three weeks does not want twenty-one
    notifications for agreeing to start it again.
    """
    obligation = await service.set_paused(
        user_id=user_id, obligation_id=obligation_id, paused=False
    )
    await _changed(sio, obligation, "resumed", actor_id=user_id)
    return _out(obligation, user_id)


@router.post(
    "/{obligation_id}/reassign",
    response_model=ObligationOut,
    summary="Somebody else is doing it",
)
async def reassign_obligation(
    obligation_id: str,
    body: ReassignRequest,
    service: ServiceDep,
    sio: SioDep,
    user_id: CurrentUserId,
) -> ObligationOut:
    """Closes this one and opens a fresh obligation for the new owner.

    Returns the new one, since that is what the caller now cares about.
    Rewriting `owner_id` in place would have been less code and would have
    quietly erased the fact that the first person was asked, and nudged.
    """
    obligation = await service.reassign(
        user_id=user_id, obligation_id=obligation_id, new_owner_id=body.owner_id
    )
    # The audience of the *new* row, plus whoever did it — which is how the
    # person who just handed the task on finds out their own list changed.
    await _changed(sio, obligation, "reassigned", actor_id=user_id)
    return _out(obligation, user_id)


@router.post(
    "/{obligation_id}/accept",
    response_model=ObligationOut,
    summary="Yes, I will do this",
)
async def accept_obligation(
    obligation_id: str, service: ServiceDep, sio: SioDep, user_id: CurrentUserId
) -> ObligationOut:
    """The owner's alone to say.

    `complete` is open to either party, because the person waiting often
    learns first that a thing was delivered. Accepting is different: it is
    consent, and consent recorded on somebody else's behalf is not consent.

    Until now this could only be inferred from a chat reply — a model reading
    "ok, will do", which is right most of the time. This is what the rest of
    the time looks like.
    """
    obligation = await service.accept(user_id=user_id, obligation_id=obligation_id)
    await _changed(sio, obligation, "accepted", actor_id=user_id)
    return _out(obligation, user_id)


@router.post(
    "/{obligation_id}/decline",
    response_model=ObligationOut,
    summary="No, I am not going to do this",
)
async def decline_obligation(
    obligation_id: str, service: ServiceDep, sio: SioDep, user_id: CurrentUserId
) -> ObligationOut:
    """Terminal, and deliberately not the same as cancelling.

    Cancelled means the reason for the task stopped existing. Declined means
    somebody was asked and said no — the work is still undone and nobody is
    doing it, which is the one thing the person waiting actually needs to
    know. Collapsing the two would lose it.
    """
    obligation = await service.decline(user_id=user_id, obligation_id=obligation_id)
    await _changed(sio, obligation, "declined", actor_id=user_id)
    return _out(obligation, user_id)

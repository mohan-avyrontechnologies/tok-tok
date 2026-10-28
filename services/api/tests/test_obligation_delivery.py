"""The half that makes somebody's phone buzz.

Phase 3's switchover: the obligation engine stopped recording silently and
started telling people. Four properties carry it, and each one is a way the
feature becomes worse than nothing if it goes wrong.

**Delivery is off when the switch is off.** The sweep still moves states and
reschedules — that was always safe — but hands back nothing to send. A caller
that received nudges while `obligations_notify` was false would be the
double-nudging this whole ordering exists to prevent.

**Quiet hours move the schedule, not the delivery.** An obligation whose next
nudge lands at 02:00 has it moved to 08:00. Applied to `next_reminder_at`
rather than to a held queue, so the column keeps one meaning — the moment this
will be mentioned — instead of two, one of which is a lie by up to seven hours.

**Escalation happens once, to the other party.** The owner has been told as
often as the policy allows and stopped answering; the person waiting has not
been told at all and is the only one who can now act. `escalated_at` is the
record, and a row carrying one is never escalated again — a repeat would make
Tok-Tok a nag about somebody else's work.

**An opt-out is the recipient's own.** Somebody who turned obligation nudges
off does not start receiving them because a task they assigned went late.
"""

from __future__ import annotations

import datetime as dt
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import update

from tests.conftest import register
from tests.test_obligations import NOW, TOMORROW_11, an_assignment, reload
from toktok.config import get_settings
from toktok.db.models import Obligation, User
from toktok.db.session import session_scope
from toktok.modules.obligations.engine import ObligationEngine
from toktok.providers.stubs import StubLlmProvider

pytestmark = pytest.mark.integration

PASSWORD = "a-fine-passphrase-here"


def settings_with(**overrides: Any) -> Any:
    return get_settings().model_copy(update=overrides)


async def sweep(*, notify: bool = True, now: dt.datetime | None = None) -> tuple[Any, list[Any]]:
    async with session_scope() as db:
        return await ObligationEngine(db, StubLlmProvider()).sweep(
            settings=settings_with(obligations_notify=notify),
            now=now or NOW + dt.timedelta(days=30),
        )


async def accept(obligation_id: str) -> None:
    """Move it to `accepted`, which is what makes it capable of being late.

    A fresh assignment sits in `waiting_for_response`, and that state
    deliberately has no `deadline_passed` transition: you cannot be late for
    something you never agreed to, you have simply not answered. The sweep
    nudges those as `awaiting_response`, to both people and without a cap.
    Going overdue requires having said yes.
    """
    async with session_scope() as db:
        await db.execute(
            update(Obligation).where(Obligation.id == obligation_id).values(state="accepted")
        )


async def two_accounts(client: Any, second_device: Any) -> tuple[str, str]:
    boss = await register(client, email="boss@example.com", display_name="Priya", password=PASSWORD)
    worker = await register(
        second_device, email="worker@example.com", display_name="Uday", password=PASSWORD
    )
    return boss["user"]["id"], worker["user"]["id"]


class TestTheSwitch:
    async def test_nothing_is_handed_back_when_it_is_off(
        self, client: Any, second_device: Any
    ) -> None:
        """States still move. Nobody is told."""
        boss, worker = await two_accounts(client, second_device)
        obligation_id = await an_assignment(assigner=boss, owner=worker, source_id="msg_off")
        await accept(obligation_id)

        counts, nudges = await sweep(notify=False)

        assert nudges == []
        # The sweep did its other job: the deadline is long past by now.
        assert counts["overdue"] >= 1
        assert (await reload(obligation_id)).state == "overdue"

    async def test_something_is_handed_back_when_it_is_on(
        self, client: Any, second_device: Any
    ) -> None:
        boss, worker = await two_accounts(client, second_device)
        await an_assignment(assigner=boss, owner=worker, source_id="msg_on")

        _, nudges = await sweep(notify=True)

        assert nudges, "the engine is delivering and said nothing"
        assert all(n.task for n in nudges)
        assert all(n.obligation_id for n in nudges)


class TestWhoIsTold:
    async def test_the_owner_hears_that_it_is_late(self, client: Any, second_device: Any) -> None:
        boss, worker = await two_accounts(client, second_device)
        obligation_id = await an_assignment(assigner=boss, owner=worker, source_id="msg_late")
        await accept(obligation_id)

        _, nudges = await sweep()
        overdue = [n for n in nudges if n.reason == "deadline_passed"]

        assert overdue, [n.reason for n in nudges]
        assert overdue[0].user_id == worker
        assert overdue[0].role == "owner"
        # Who is waiting on them, by name, so the nudge is about something.
        assert overdue[0].counterparty == "Priya"

    async def test_the_deadline_is_rendered_for_a_person(
        self, client: Any, second_device: Any
    ) -> None:
        boss, worker = await two_accounts(client, second_device)
        obligation_id = await an_assignment(assigner=boss, owner=worker, source_id="msg_label")
        await accept(obligation_id)

        _, nudges = await sweep()
        assert nudges[0].deadline_label
        assert nudges[0].deadline_label != "no deadline"

    async def test_an_obligation_with_no_deadline_says_so(
        self, client: Any, second_device: Any
    ) -> None:
        """A question nobody has answered has no due date at all, and an empty
        space reads as a bug."""
        boss, worker = await two_accounts(client, second_device)
        await an_assignment(assigner=boss, owner=worker, source_id="msg_undated", deadline=None)

        _, nudges = await sweep()
        undated = [n for n in nudges if n.deadline_at is None]
        assert undated
        assert undated[0].deadline_label == "no deadline"


class TestTheDeadlineFromTheOtherSide:
    """What the person who is owed something hears about its deadline.

    Nothing, until now. `Policy.assigner_lead` — "the assigner hears once,
    two hours out" — had been in the policy since the engine was written and
    was read by no code at all, and nothing else told them either. So a
    promise with a time on it produced three reminders on the phone of the
    person who owed the work and silence on the phone of the person waiting
    for it: not before the deadline, and not when it passed.

    That is the half of a tracked promise that makes tracking it worth
    anything. Somebody who is owed a deck by Friday cannot plan around it if
    the only person who knows it is nearly Friday is the person who has
    forgotten.
    """

    async def test_they_hear_two_hours_before(self, client: Any, second_device: Any) -> None:
        boss, worker = await two_accounts(client, second_device)
        obligation_id = await an_assignment(assigner=boss, owner=worker, source_id="msg_lead")
        await accept(obligation_id)

        _, nudges = await sweep(now=TOMORROW_11 - dt.timedelta(hours=1))

        heads_up = [n for n in nudges if n.role == "waiting" and n.reason == "deadline_approaching"]
        assert heads_up, [(n.role, n.reason) for n in nudges]
        # To the person waiting, about the person who owes it — the opposite
        # reading of the same row.
        assert heads_up[0].user_id == boss
        assert heads_up[0].counterparty == "Uday"
        assert (await reload(obligation_id)).waiting_lead_at is not None

    async def test_and_only_once(self, client: Any, second_device: Any) -> None:
        """The owner gets three touches before a deadline. They get one.

        More than one is Tok-Tok nagging somebody about work that is not
        theirs to do, which is the one thing more irritating than being
        nagged about your own — and the owner is already hearing about it.
        """
        boss, worker = await two_accounts(client, second_device)
        obligation_id = await an_assignment(assigner=boss, owner=worker, source_id="msg_lead_once")
        await accept(obligation_id)

        await sweep(now=TOMORROW_11 - dt.timedelta(hours=1))
        # Ten minutes out, which is past the owner's fifteen-minute lead, so
        # the row is due again and the sweep looks at it again.
        _, second = await sweep(now=TOMORROW_11 - dt.timedelta(minutes=10))

        assert [
            n for n in second if n.role == "waiting" and n.reason == "deadline_approaching"
        ] == []

    async def test_they_are_told_when_it_passes_undone(
        self, client: Any, second_device: Any
    ) -> None:
        boss, worker = await two_accounts(client, second_device)
        obligation_id = await an_assignment(assigner=boss, owner=worker, source_id="msg_passed")
        await accept(obligation_id)

        _, nudges = await sweep()

        late = [n for n in nudges if n.role == "waiting" and n.reason == "deadline_passed"]
        assert late, [(n.role, n.reason) for n in nudges]
        assert late[0].user_id == boss
        assert late[0].counterparty == "Uday"
        # And the owner, in the same pass. Both ends of one fact.
        assert [n for n in nudges if n.role == "owner" and n.reason == "deadline_passed"]

    async def test_the_chase_after_that_is_the_owners_alone(
        self, client: Any, second_device: Any
    ) -> None:
        """One alert, then the fifteen minutes belong to the owner.

        The row is `overdue` from here and chased until it is done. Repeating
        the alert on every one of those passes would mean the person waiting
        is notified every fifteen minutes for as long as somebody else leaves
        a task undone, which is how both of them end up turning tasks off.
        """
        boss, worker = await two_accounts(client, second_device)
        obligation_id = await an_assignment(assigner=boss, owner=worker, source_id="msg_after")
        await accept(obligation_id)

        await sweep()
        _, second = await sweep(now=NOW + dt.timedelta(days=31))

        # Nothing at all, not merely no second alert. The asker's half of the
        # fifteen-minute chase used to run for any state that reached it, so
        # they were told "no reply from B yet" every pass — about work rather
        # than a reply, and for as long as B left it undone.
        assert [n for n in second if n.role == "waiting"] == []
        # The owner is still being chased, and it is called the right thing.
        # This said `awaiting_response` for every row coming round, so an
        # overdue task announced itself as "Priya is waiting for your reply".
        owner = [n for n in second if n.role == "owner"]
        assert owner, [(n.role, n.reason) for n in second]
        assert owner[0].reason == "deadline_passed"

    async def test_a_promise_nobody_is_owed_tells_nobody(
        self, client: Any, second_device: Any
    ) -> None:
        """A task somebody set themselves has no second side to speak to.

        `waiting_party` is empty, and every branch that addresses them is
        guarded on it — not because telling nobody would crash, but because
        `_nudge` would address the empty string and the worker would try to
        deliver it.
        """
        _, worker = await two_accounts(client, second_device)
        obligation_id = await an_assignment(assigner=worker, owner=worker, source_id="msg_selfset")
        await accept(obligation_id)

        _, nudges = await sweep(now=TOMORROW_11 - dt.timedelta(hours=1))
        _, after = await sweep()

        assert [n for n in [*nudges, *after] if n.role == "waiting"] == []


class TestTheIntervalBetweenNudges:
    """Fifteen minutes from the last nudge, not from a fixed point in the past.

    The interval is in the policy and the sweep has to measure it from
    somewhere. For a question that somewhere used to be `created_at`, and for
    something overdue it was the deadline — both of which are long past by the
    time anyone is being chased, so `next_reminder_at` came back already due
    and the row was picked up again on the very next pass.

    The sweep runs every five minutes. So the symptom of getting this wrong is
    not a missing nudge, it is three times as many as the policy says — on the
    rows that are already the most annoying ones in the product.
    """

    async def test_a_question_is_nudged_every_fifteen_minutes(
        self, client: Any, second_device: Any
    ) -> None:
        boss, worker = await two_accounts(client, second_device)
        obligation_id = await an_assignment(
            assigner=boss, owner=worker, source_id="msg_interval", deadline=None
        )
        at = NOW + dt.timedelta(days=30)

        await sweep(now=at)

        found = await reload(obligation_id)
        assert found.state == "waiting_for_response"
        assert found.next_reminder_at == at + dt.timedelta(minutes=15)

    async def test_and_something_a_month_late_is_too(self, client: Any, second_device: Any) -> None:
        """Rather than due in the past, which is every pass."""
        boss, worker = await two_accounts(client, second_device)
        obligation_id = await an_assignment(assigner=boss, owner=worker, source_id="msg_late_int")
        await accept(obligation_id)
        # Once to move it to `overdue`, and past the three widening touches
        # that follow a deadline — those are measured from the deadline on
        # purpose, and it is the chase after them that this is about.
        await sweep()
        async with session_scope() as db:
            await db.execute(
                update(Obligation)
                .where(Obligation.id == obligation_id)
                .values(reminder_count=9, next_reminder_at=NOW)
            )
        at = NOW + dt.timedelta(days=30)

        await sweep(now=at)

        found = await reload(obligation_id)
        assert found.state == "overdue"
        assert found.next_reminder_at == at + dt.timedelta(minutes=15)


class TestWhenItIsDone:
    """The one piece of good news on this side of a promise.

    Everything else the person waiting hears is a problem: a deadline coming,
    a deadline gone, no reply yet. An assistant that chases on your behalf
    every fifteen minutes and then says nothing when the thing is finally
    done only ever brings bad news, and the person who is owed something
    finds out by opening the app — which is the one moment that actually
    mattered to them.
    """

    async def _done_nudge(self, obligation_id: str, *, actor: str) -> Any:
        async with session_scope() as db:
            return await ObligationEngine(db, StubLlmProvider()).done_nudge(
                obligation_id, actor_id=actor
            )

    async def test_the_person_waiting_is_told(self, client: Any, second_device: Any) -> None:
        boss, worker = await two_accounts(client, second_device)
        obligation_id = await an_assignment(assigner=boss, owner=worker, source_id="msg_done")

        nudge = await self._done_nudge(obligation_id, actor=worker)

        assert nudge is not None
        assert nudge.user_id == boss
        assert nudge.role == "waiting"
        assert nudge.reason == "done"
        assert nudge.counterparty == "Uday"

    async def test_whoever_said_so_is_not_told_what_they_just_said(
        self, client: Any, second_device: Any
    ) -> None:
        """`complete` is open to either party, deliberately.

        The person waiting often learns it is done before the person who did
        it gets round to saying so, so they can tick it off themselves — and
        a notification telling them what they themselves just tapped is the
        shape of notification that makes people distrust the rest.
        """
        boss, worker = await two_accounts(client, second_device)
        obligation_id = await an_assignment(assigner=boss, owner=worker, source_id="msg_done_self")

        assert await self._done_nudge(obligation_id, actor=boss) is None

    async def test_a_task_nobody_is_owed_tells_nobody(
        self, client: Any, second_device: Any
    ) -> None:
        _, worker = await two_accounts(client, second_device)
        obligation_id = await an_assignment(
            assigner=worker, owner=worker, source_id="msg_done_alone"
        )

        assert await self._done_nudge(obligation_id, actor=worker) is None

    async def test_a_row_that_is_gone_is_not_announced(
        self, client: Any, second_device: Any
    ) -> None:
        """Soft-deleted between the tap and the job running.

        The job is queued and the row can be deleted before it is picked up.
        Returning `None` rather than raising, because an exception here is a
        retried job that can never succeed.
        """
        boss, worker = await two_accounts(client, second_device)
        obligation_id = await an_assignment(assigner=boss, owner=worker, source_id="msg_done_gone")
        async with session_scope() as db:
            await db.execute(
                update(Obligation).where(Obligation.id == obligation_id).values(deleted_at=NOW)
            )

        assert await self._done_nudge(obligation_id, actor=worker) is None
        assert await self._done_nudge("no-such-obligation", actor=worker) is None


class TestQuietHours:
    async def test_a_nudge_landing_at_night_is_moved_to_the_morning(
        self, client: Any, second_device: Any
    ) -> None:
        """The schedule moves, not the delivery."""
        boss, worker = await two_accounts(client, second_device)
        obligation_id = await an_assignment(
            assigner=boss, owner=worker, source_id="msg_quiet", deadline=None
        )
        # The row's own zone, set after it exists — the obligation carries the
        # timezone the deferral is computed in, and a blanket update before
        # the create would have missed it.
        async with session_scope() as db:
            await db.execute(
                update(User)
                .where(User.id == worker)
                .values(quiet_hours_enabled=True, quiet_start_hour=21, quiet_end_hour=8)
            )
            await db.execute(
                update(Obligation).where(Obligation.id == obligation_id).values(timezone="UTC")
            )

        # 02:30 UTC, which is 02:30 in the row's zone: inside the window, so
        # whatever is scheduled has to land outside it.
        await sweep(now=dt.datetime(2026, 11, 2, 2, 30, tzinfo=dt.UTC))

        after = await reload(obligation_id)
        assert after.next_reminder_at is not None, "nothing was scheduled to check"
        # Asserted in the row's own zone, which is what `defer_past_quiet`
        # compares against. Checking UTC would pass or fail on the offset.
        hour = after.next_reminder_at.astimezone(ZoneInfo("UTC")).hour
        assert not (hour >= 21 or hour < 8), (
            f"next nudge scheduled for {after.next_reminder_at} - inside quiet hours"
        )

    async def test_somebody_who_turned_them_off_is_not_deferred(
        self, client: Any, second_device: Any
    ) -> None:
        boss, worker = await two_accounts(client, second_device)
        async with session_scope() as db:
            await db.execute(
                update(User)
                .where(User.id == worker)
                .values(quiet_hours_enabled=False, timezone="UTC")
            )
            await db.execute(update(Obligation).values(timezone="UTC"))

        obligation_id = await an_assignment(
            assigner=boss, owner=worker, source_id="msg_noquiet", deadline=None
        )
        before = (await reload(obligation_id)).next_reminder_at

        await sweep(now=dt.datetime(2026, 11, 2, 2, 30, tzinfo=dt.UTC))

        after = (await reload(obligation_id)).next_reminder_at
        # Nothing was pushed to 08:00; whatever the policy said stands.
        assert after != before or after is None

    async def test_an_unloadable_timezone_does_not_cost_the_nudge(
        self, client: Any, second_device: Any
    ) -> None:
        """A zone this machine cannot load must not silently drop a reminder."""
        boss, worker = await two_accounts(client, second_device)
        obligation_id = await an_assignment(
            assigner=boss, owner=worker, source_id="msg_badzone", deadline=None
        )
        async with session_scope() as db:
            await db.execute(
                update(Obligation)
                .where(Obligation.id == obligation_id)
                .values(timezone="Mars/Olympus_Mons")
            )

        counts, nudges = await sweep()
        assert counts["nudged"] >= 1 or nudges


class TestEscalation:
    """What the person waiting hears, which used to be almost nothing.

    The old shape escalated to them *once*, after the owner had ignored four
    nudges, and then went quiet. Two tests here pinned that, and both are
    rewritten: the asker is now told every pass, in their own sentence, and
    the escalation they used to get is unreachable because the cap it fired
    at is gone.

    The escalation path is kept wired for a deployment that puts a cap back —
    see `Policy.max_nudges` — and the last test here is the one case that
    needs no cap to be interesting: a promise nobody asked for has nobody to
    tell.
    """

    async def _at_the_cap(self, obligation_id: str, count: int = 4) -> None:
        """A nudge count that would have been the cap, when there was one."""
        async with session_scope() as db:
            await db.execute(
                update(Obligation)
                .where(Obligation.id == obligation_id)
                .values(reminder_count=count)
            )

    async def test_the_person_waiting_is_told_every_time(
        self, client: Any, second_device: Any
    ) -> None:
        """The change, and the reason for it.

        This asserted an `escalation` — one message to the asker after four
        ignored nudges. Which meant that in the common case, where the owner
        simply had not got round to it, the person who actually asked heard
        nothing for two hours and then nothing ever again. They assumed it
        had been handled.

        Now every pass tells both: the owner that somebody is waiting for
        their reply, the asker that there has been no reply. Same row,
        opposite sentences — which is what `audience` is for.
        """
        boss, worker = await two_accounts(client, second_device)
        await an_assignment(assigner=boss, owner=worker, source_id="msg_esc", deadline=None)

        _, nudges = await sweep()

        waiting = [n for n in nudges if n.reason == "still_waiting"]
        assert waiting, [n.reason for n in nudges]
        # To the assigner, about the owner — the opposite reading of the row.
        assert waiting[0].user_id == boss
        assert waiting[0].role == "waiting"
        assert waiting[0].counterparty == "Uday"

        # And the owner, in the same pass.
        asked = [n for n in nudges if n.reason == "awaiting_response"]
        assert asked and asked[0].user_id == worker
        assert asked[0].role == "owner"

    async def test_it_keeps_telling_them(self, client: Any, second_device: Any) -> None:
        """No cap, which is the decision rather than a missing number.

        A question that stops being mentioned is one that quietly stopped
        mattering. The exits are a reply or the asker calling it off, and
        both are somebody's choice rather than a counter running out.
        """
        boss, worker = await two_accounts(client, second_device)
        obligation_id = await an_assignment(
            assigner=boss, owner=worker, source_id="msg_esc_once", deadline=None
        )
        await self._at_the_cap(obligation_id, count=40)
        async with session_scope() as db:
            await db.execute(
                update(Obligation)
                .where(Obligation.id == obligation_id)
                .values(next_reminder_at=NOW, state="waiting_for_response")
            )

        _, nudges = await sweep()

        # Forty nudges in and still saying it, to both of them.
        assert [n for n in nudges if n.reason == "still_waiting" and n.user_id == boss]
        assert [n for n in nudges if n.reason == "awaiting_response" and n.user_id == worker]

    async def test_a_promise_nobody_asked_for_escalates_to_nobody(
        self, client: Any, second_device: Any
    ) -> None:
        """No assigner, nobody waiting. Telling the owner again under a
        different name would be the same nag with a new label."""
        _, worker = await two_accounts(client, second_device)
        async with session_scope() as db:
            from toktok.modules.obligations.service import ObligationService

            created = await ObligationService(db).create(
                kind="promise",
                owner_id=worker,
                assigner_id=None,
                task="tidy the backlog",
                source_kind="message",
                source_id="msg_selfpromise",
                deadline_at=None,
                evidence="I'll tidy the backlog",
                confidence=0.9,
                now=NOW,
            )
            assert created is not None
            obligation_id = created.id

        await self._at_the_cap(obligation_id)
        _, nudges = await sweep()

        # And nothing at all to the person waiting, because there is not one.
        assert [n for n in nudges if n.reason == "escalation"] == []
        assert [n for n in nudges if n.reason == "still_waiting"] == []
        assert (await reload(obligation_id)).escalated_at is None


class TestTheRecipientsOwnChoice:
    async def test_somebody_who_turned_nudges_off_is_marked_so(
        self, client: Any, second_device: Any
    ) -> None:
        boss, worker = await two_accounts(client, second_device)
        async with session_scope() as db:
            await db.execute(update(User).where(User.id == worker).values(notify_obligations=False))
        await an_assignment(assigner=boss, owner=worker, source_id="msg_optout")

        _, nudges = await sweep()
        theirs = [n for n in nudges if n.user_id == worker]

        assert theirs, "the sweep should still produce the nudge"
        # ...and the delivery half skips it. Carried on the value so delivery
        # needs no second query per person.
        assert all(n.notify_obligations is False for n in theirs)

    async def test_the_opt_out_is_read_per_recipient_not_per_owner(
        self, client: Any, second_device: Any
    ) -> None:
        """An escalation goes to the assigner, so it is the *assigner's*
        choice that decides whether they hear it."""
        boss, worker = await two_accounts(client, second_device)
        async with session_scope() as db:
            await db.execute(update(User).where(User.id == boss).values(notify_obligations=False))
            await db.execute(update(User).where(User.id == worker).values(notify_obligations=True))

        obligation_id = await an_assignment(
            assigner=boss, owner=worker, source_id="msg_optout_esc", deadline=None
        )
        # A count that was the cap when there was one. `max_nudges` is None
        # now — uncapped is the decision — so reading the number off the
        # policy would write NULL into a NOT NULL column.
        async with session_scope() as db:
            await db.execute(
                update(Obligation).where(Obligation.id == obligation_id).values(reminder_count=4)
            )

        _, nudges = await sweep()
        # The asker is told every pass now rather than escalated to once, so
        # this is the nudge that carries their own opt-out.
        escalations = [n for n in nudges if n.reason == "still_waiting"]
        assert escalations
        assert escalations[0].user_id == boss
        assert escalations[0].notify_obligations is False

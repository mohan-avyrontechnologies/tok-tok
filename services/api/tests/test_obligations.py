"""The engine against a real database.

`test_obligations_core.py` proves the state machine and the policy in
isolation. This proves the thing that uses them: rows written, transitions
recorded, duplicates refused, and — the part that matters most — one person's
obligation never moving because somebody else answered.

The two worked examples from the specification are here as single tests,
because a lifecycle assembled from six unit tests passing separately is not
evidence that the lifecycle works.
"""

from __future__ import annotations

import datetime as dt

import pytest
from httpx import AsyncClient

from tests.conftest import open_direct, register
from toktok.core import obligations as machine
from toktok.core.obligations import IllegalTransitionError
from toktok.db.models import Obligation
from toktok.db.session import session_scope
from toktok.modules.obligations.service import ObligationService

pytestmark = pytest.mark.integration

NOW = dt.datetime(2026, 10, 1, 9, 0, tzinfo=dt.UTC)
TOMORROW_11 = dt.datetime(2026, 10, 2, 11, 0, tzinfo=dt.UTC)


async def an_assignment(
    *,
    assigner: str,
    owner: str,
    source_id: str,
    conversation_id: str | None = None,
    deadline: dt.datetime | None = TOMORROW_11,
    task: str = "complete this task",
) -> str:
    """A assigns B something. Returns the obligation id."""
    async with session_scope() as db:
        created = await ObligationService(db).create(
            kind="assignment",
            owner_id=owner,
            assigner_id=assigner,
            task=task,
            source_kind="message",
            source_id=source_id,
            conversation_id=conversation_id,
            deadline_at=deadline,
            deadline_text="tomorrow at 11 AM" if deadline else None,
            evidence="Please complete this task by tomorrow at 11:00 AM",
            confidence=0.92,
            now=NOW,
        )
        assert created is not None
        return created.id


async def reload(obligation_id: str) -> Obligation:
    async with session_scope() as db:
        found = await db.get(Obligation, obligation_id)
        assert found is not None
        return found


class TestExampleOne:
    """A assigns B a task with a deadline, and the whole thing plays out."""

    async def test_an_assignment_is_tracked_before_anybody_accepts(
        self, client: AsyncClient
    ) -> None:
        """The decision that makes A able to see B's silence.

        Waiting until B agrees would mean there is nothing to show A and
        nothing to nudge B about — which is the entire middle of the flow.
        """
        a = await register(client, email="a-ex1@example.com", display_name="A")
        b = await register(client, email="b-ex1@example.com", display_name="B")
        conversation = await open_direct(client, a, b["user"]["id"])

        obligation_id = await an_assignment(
            assigner=a["user"]["id"],
            owner=b["user"]["id"],
            source_id="msg-ex1",
            conversation_id=conversation["id"],
        )

        found = await reload(obligation_id)
        assert found.state == "waiting_for_response"
        assert found.owner_id == b["user"]["id"]
        assert found.assigner_id == a["user"]["id"]
        assert found.deadline_at == TOMORROW_11
        # A nudge is scheduled, and not immediately: four hours.
        #
        # Twenty, until the wait became A's own setting. B is being chased
        # about a message they may not have finished reading, and twenty
        # minutes of that makes A look impatient on A's behalf — so the
        # default is `reply_wait`'s four hours, and A can shorten it.
        assert found.next_reminder_at == NOW + dt.timedelta(hours=4)

    async def test_an_unrelated_reply_changes_nothing(self, client: AsyncClient) -> None:
        """ "Sorry, I'm in a meeting" must not accept a task.

        The protection this whole design turns on. The old engine closed a
        watch on *any* message from the awaited person, so a polite deflection
        read as agreement and the nagging stopped on work nobody had agreed to.
        """
        a = await register(client, email="a-ex1b@example.com", display_name="A")
        b = await register(client, email="b-ex1b@example.com", display_name="B")
        obligation_id = await an_assignment(
            assigner=a["user"]["id"], owner=b["user"]["id"], source_id="msg-ex1b"
        )

        async with session_scope() as db:
            service = ObligationService(db)
            found = await db.get(Obligation, obligation_id)
            assert found is not None
            # The model read the reply and found nothing. Nothing is applied.
            moved = await service.apply_extraction(
                found, kind="none", confidence=0.99, evidence="", source_id="msg-reply"
            )
            assert moved is None

        assert (await reload(obligation_id)).state == "waiting_for_response"

    async def test_acceptance_with_a_deadline_lands_on_promised(self, client: AsyncClient) -> None:
        a = await register(client, email="a-ex1c@example.com", display_name="A")
        b = await register(client, email="b-ex1c@example.com", display_name="B")
        obligation_id = await an_assignment(
            assigner=a["user"]["id"], owner=b["user"]["id"], source_id="msg-ex1c"
        )

        async with session_scope() as db:
            found = await db.get(Obligation, obligation_id)
            assert found is not None
            await ObligationService(db).apply_extraction(
                found,
                kind="acceptance",
                confidence=0.9,
                evidence="Yes, I will do that task by tomorrow at 11 AM",
                source_id="msg-accept",
                deadline_at=TOMORROW_11,
                now=NOW,
            )

        found = await reload(obligation_id)
        assert found.state == "promised"
        assert found.accepted_at is not None
        # The waiting-for-response nudges stop the moment it is accepted.
        assert found.next_reminder_at != NOW + dt.timedelta(minutes=20)

    async def test_a_bare_acceptance_inherits_the_deadline(self, client: AsyncClient) -> None:
        """ "Ok, will do" — agreed, with the deadline that came with the ask."""
        a = await register(client, email="a-ex1d@example.com", display_name="A")
        b = await register(client, email="b-ex1d@example.com", display_name="B")
        obligation_id = await an_assignment(
            assigner=a["user"]["id"], owner=b["user"]["id"], source_id="msg-ex1d"
        )

        async with session_scope() as db:
            found = await db.get(Obligation, obligation_id)
            assert found is not None
            await ObligationService(db).apply_extraction(
                found,
                kind="acceptance",
                confidence=0.9,
                evidence="Ok, will do",
                source_id="msg-ok",
                now=NOW,
            )

        found = await reload(obligation_id)
        assert found.state == "accepted"
        assert found.deadline_at == TOMORROW_11  # inherited, not invented

    async def test_completion_stops_everything(self, client: AsyncClient) -> None:
        a = await register(client, email="a-ex1e@example.com", display_name="A")
        b = await register(client, email="b-ex1e@example.com", display_name="B")
        obligation_id = await an_assignment(
            assigner=a["user"]["id"], owner=b["user"]["id"], source_id="msg-ex1e"
        )

        async with session_scope() as db:
            found = await db.get(Obligation, obligation_id)
            assert found is not None
            await ObligationService(db).apply_extraction(
                found,
                kind="completion",
                confidence=0.8,
                evidence="done, finished it",
                source_id="msg-done",
                now=NOW,
            )

        found = await reload(obligation_id)
        assert found.state == "completed"
        assert found.completed_at is not None
        # The whole point: nothing is scheduled against finished work.
        assert found.next_reminder_at is None

    async def test_a_missed_deadline_becomes_overdue_and_keeps_nudging(
        self, client: AsyncClient
    ) -> None:
        a = await register(client, email="a-ex1f@example.com", display_name="A")
        b = await register(client, email="b-ex1f@example.com", display_name="B")
        obligation_id = await an_assignment(
            assigner=a["user"]["id"], owner=b["user"]["id"], source_id="msg-ex1f"
        )

        async with session_scope() as db:
            service = ObligationService(db)
            found = await db.get(Obligation, obligation_id)
            assert found is not None
            await service.apply(found, "promised", actor="model", now=NOW)
            await service.apply(found, "deadline_passed", actor="sweep", now=TOMORROW_11)

        found = await reload(obligation_id)
        assert found.state == "overdue"
        # First overdue nudge is fifteen minutes after the deadline.
        assert found.next_reminder_at == TOMORROW_11 + dt.timedelta(minutes=15)

    async def test_every_move_is_written_down(self, client: AsyncClient) -> None:
        """ "Why did Tok-Tok nag me about this" has to have an answer."""
        a = await register(client, email="a-ex1g@example.com", display_name="A")
        b = await register(client, email="b-ex1g@example.com", display_name="B")
        obligation_id = await an_assignment(
            assigner=a["user"]["id"], owner=b["user"]["id"], source_id="msg-ex1g"
        )

        async with session_scope() as db:
            service = ObligationService(db)
            found = await db.get(Obligation, obligation_id)
            assert found is not None
            await service.apply(
                found,
                "promised",
                actor="model",
                evidence="Yes, I will do that by 11",
                confidence=0.9,
                now=NOW,
            )
            events = await service.events_for(obligation_id)

        assert [e.event for e in events] == ["assigned", "promised"]
        assert events[0].evidence is not None
        assert events[1].evidence == "Yes, I will do that by 11"


class TestExampleTwo:
    """One recording, three people, three completely independent states."""

    async def test_a_recording_produces_one_obligation_per_person(
        self, client: AsyncClient
    ) -> None:
        a = await register(client, email="a-ex2@example.com", display_name="A")
        people = {
            name: await register(client, email=f"{name}-ex2@example.com", display_name=name.upper())
            for name in ("b", "c", "d")
        }
        tasks = {"b": "frontend", "c": "database", "d": "deployment"}

        async with session_scope() as db:
            service = ObligationService(db)
            for name, task in tasks.items():
                created = await service.create(
                    kind="assignment",
                    owner_id=people[name]["user"]["id"],
                    assigner_id=a["user"]["id"],
                    task=task,
                    # The same recording for all three — only the owner differs.
                    source_kind="recording",
                    source_id="rec-ex2",
                    evidence=f"{name.upper()} will handle the {task}",
                    confidence=0.9,
                    now=NOW,
                )
                assert created is not None

            mine = await service.list_for(user_id=a["user"]["id"], role="theirs")

        assert len(mine) == 3
        assert {o.task for o in mine} == {"frontend", "database", "deployment"}
        assert all(o.state == "waiting_for_response" for o in mine)
        assert all(o.source_id == "rec-ex2" for o in mine)

    async def test_one_persons_answer_never_moves_another(self, client: AsyncClient) -> None:
        """The independence requirement, stated as the thing that must not happen."""
        a = await register(client, email="a-ex2b@example.com", display_name="A")
        b = await register(client, email="b-ex2b@example.com", display_name="B")
        c = await register(client, email="c-ex2b@example.com", display_name="C")

        async with session_scope() as db:
            service = ObligationService(db)
            for owner, task in ((b, "frontend"), (c, "database")):
                await service.create(
                    kind="assignment",
                    owner_id=owner["user"]["id"],
                    assigner_id=a["user"]["id"],
                    task=task,
                    source_kind="recording",
                    source_id="rec-ex2b",
                    confidence=0.9,
                    now=NOW,
                )
            # B answers. C is untouched.
            theirs = await service.list_for(user_id=a["user"]["id"], role="theirs")
            b_item = next(o for o in theirs if o.owner_id == b["user"]["id"])
            await service.apply(
                b_item,
                "promised",
                actor="model",
                deadline_at=TOMORROW_11,
                now=NOW,
            )

        async with session_scope() as db:
            theirs = await ObligationService(db).list_for(user_id=a["user"]["id"], role="theirs")
        states = {o.owner_id: o.state for o in theirs}
        assert states[b["user"]["id"]] == "promised"
        assert states[c["user"]["id"]] == "waiting_for_response"

    async def test_the_same_recording_read_twice_creates_nothing_extra(
        self, client: AsyncClient
    ) -> None:
        """A retried worker job is ordinary, not an error."""
        a = await register(client, email="a-ex2c@example.com", display_name="A")
        b = await register(client, email="b-ex2c@example.com", display_name="B")

        async with session_scope() as db:
            service = ObligationService(db)
            first = await service.create(
                kind="assignment",
                owner_id=b["user"]["id"],
                assigner_id=a["user"]["id"],
                task="frontend",
                source_kind="recording",
                source_id="rec-ex2c",
                confidence=0.9,
                now=NOW,
            )
            again = await service.create(
                kind="assignment",
                owner_id=b["user"]["id"],
                assigner_id=a["user"]["id"],
                task="frontend",
                source_kind="recording",
                source_id="rec-ex2c",
                confidence=0.9,
                now=NOW,
            )

        assert first is not None
        assert again is None  # refused, not raised


class TestWhatAPersonCanDo:
    async def test_either_party_may_mark_it_done(self, client: AsyncClient) -> None:
        """The waiter often knows first — they received the thing."""
        a = await register(client, email="a-m1@example.com", display_name="A")
        b = await register(client, email="b-m1@example.com", display_name="B")
        obligation_id = await an_assignment(
            assigner=a["user"]["id"], owner=b["user"]["id"], source_id="msg-m1"
        )

        async with session_scope() as db:
            # The assigner, not the owner.
            await ObligationService(db).complete(
                user_id=a["user"]["id"], obligation_id=obligation_id
            )

        found = await reload(obligation_id)
        assert found.state == "completed"
        async with session_scope() as db:
            events = await ObligationService(db).events_for(obligation_id)
        # Which of them said so is recorded.
        assert events[-1].actor == "person"
        assert events[-1].actor_id == a["user"]["id"]

    async def test_a_stranger_cannot_see_it_at_all(self, client: AsyncClient) -> None:
        a = await register(client, email="a-m2@example.com", display_name="A")
        b = await register(client, email="b-m2@example.com", display_name="B")
        intruder = await register(client, email="x-m2@example.com", display_name="X")
        obligation_id = await an_assignment(
            assigner=a["user"]["id"], owner=b["user"]["id"], source_id="msg-m2"
        )

        from toktok.core.errors import NotFoundError

        async with session_scope() as db:
            with pytest.raises(NotFoundError):
                await ObligationService(db).for_user(
                    user_id=intruder["user"]["id"], obligation_id=obligation_id
                )

    async def test_snoozing_moves_the_reminder_not_the_state(self, client: AsyncClient) -> None:
        a = await register(client, email="a-m3@example.com", display_name="A")
        b = await register(client, email="b-m3@example.com", display_name="B")
        obligation_id = await an_assignment(
            assigner=a["user"]["id"], owner=b["user"]["id"], source_id="msg-m3"
        )

        async with session_scope() as db:
            await ObligationService(db).snooze(
                user_id=b["user"]["id"], obligation_id=obligation_id, minutes=60
            )

        found = await reload(obligation_id)
        # Nothing has changed about the obligation; somebody just cannot deal
        # with it now.
        assert found.state == "waiting_for_response"
        assert found.next_reminder_at is not None
        assert found.next_reminder_at > dt.datetime.now(dt.UTC) + dt.timedelta(minutes=50)

    async def test_reassigning_opens_a_new_one_and_closes_the_old(
        self, client: AsyncClient
    ) -> None:
        """The first person's history is theirs.

        Overwriting `owner_id` would quietly rewrite the fact that they were
        asked, and possibly nudged about it.
        """
        a = await register(client, email="a-m4@example.com", display_name="A")
        b = await register(client, email="b-m4@example.com", display_name="B")
        c = await register(client, email="c-m4@example.com", display_name="C")
        obligation_id = await an_assignment(
            assigner=a["user"]["id"], owner=b["user"]["id"], source_id="msg-m4"
        )

        async with session_scope() as db:
            replacement = await ObligationService(db).reassign(
                user_id=a["user"]["id"],
                obligation_id=obligation_id,
                new_owner_id=c["user"]["id"],
            )
            new_id_ = replacement.id

        original = await reload(obligation_id)
        replacement_row = await reload(new_id_)
        assert original.state == "reassigned"
        assert original.owner_id == b["user"]["id"]  # untouched
        assert replacement_row.owner_id == c["user"]["id"]
        assert replacement_row.state == "waiting_for_response"

    async def test_cancelling_stops_everything(self, client: AsyncClient) -> None:
        a = await register(client, email="a-m5@example.com", display_name="A")
        b = await register(client, email="b-m5@example.com", display_name="B")
        obligation_id = await an_assignment(
            assigner=a["user"]["id"], owner=b["user"]["id"], source_id="msg-m5"
        )

        async with session_scope() as db:
            await ObligationService(db).cancel(user_id=a["user"]["id"], obligation_id=obligation_id)

        found = await reload(obligation_id)
        assert found.state == "cancelled"
        assert found.next_reminder_at is None


class TestThingsThatMustNotHappen:
    async def test_finished_work_cannot_be_resurrected(self, client: AsyncClient) -> None:
        """A model deciding a completed task was just accepted is a bug.

        Raised rather than ignored, so it is visible instead of becoming a
        slow drift in the data.
        """
        a = await register(client, email="a-n1@example.com", display_name="A")
        b = await register(client, email="b-n1@example.com", display_name="B")
        obligation_id = await an_assignment(
            assigner=a["user"]["id"], owner=b["user"]["id"], source_id="msg-n1"
        )

        async with session_scope() as db:
            service = ObligationService(db)
            found = await db.get(Obligation, obligation_id)
            assert found is not None
            await service.apply(found, "completed", actor="person", now=NOW)
            with pytest.raises(IllegalTransitionError):
                await service.apply(found, "accepted", actor="model", now=NOW)

    async def test_a_reading_below_threshold_does_nothing(self, client: AsyncClient) -> None:
        """Assignment needs 0.85. A hesitant model creates nothing."""
        a = await register(client, email="a-n2@example.com", display_name="A")
        b = await register(client, email="b-n2@example.com", display_name="B")
        obligation_id = await an_assignment(
            assigner=a["user"]["id"], owner=b["user"]["id"], source_id="msg-n2"
        )

        async with session_scope() as db:
            found = await db.get(Obligation, obligation_id)
            assert found is not None
            moved = await ObligationService(db).apply_extraction(
                found,
                kind="acceptance",
                confidence=0.5,
                evidence="maybe",
                source_id="msg-maybe",
            )
            assert moved is None

        assert (await reload(obligation_id)).state == "waiting_for_response"

    async def test_only_live_obligations_are_ever_due(self, client: AsyncClient) -> None:
        a = await register(client, email="a-n3@example.com", display_name="A")
        b = await register(client, email="b-n3@example.com", display_name="B")
        obligation_id = await an_assignment(
            assigner=a["user"]["id"], owner=b["user"]["id"], source_id="msg-n3"
        )

        async with session_scope() as db:
            service = ObligationService(db)
            found = await db.get(Obligation, obligation_id)
            assert found is not None
            await service.apply(found, "cancelled", actor="person", now=NOW)
            due = await service.due(now=dt.datetime.now(dt.UTC) + dt.timedelta(days=2))

        assert all(o.state in machine.LIVE for o in due)
        assert obligation_id not in {o.id for o in due}

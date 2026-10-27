"""The data migration, run for real against seeded rows.

Item 7, stage 5. The facade has been writing obligations since stage 4b and
reading both tables; this is the migration that moves what was already
there, and these tests are the dry-run in miniature — the same checks that
have to hold on a Neon branch before anything touches production.

## Why run the real migration rather than test a mapping function

Because the mapping is not where this goes wrong. A data migration fails on
the things a unit test of a dictionary cannot see: a NOT NULL column nobody
filled, a check constraint the new row violates, an array that arrives as
None, a status with no case. So the actual `upgrade()` runs, against the
actual schema, and then the surface is asked whether anything changed.

## The property that matters

A reminder that existed before the migration looks identical through
`/v1/reminders` after it — same id, same title, same status, same moment.
Every other assertion here is a reason that could fail.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import TEST_DATABASE_URL, auth_headers, register
from toktok.core.ids import new_id
from toktok.db.models import Obligation, Reminder
from toktok.db.session import session_scope

pytestmark = pytest.mark.integration

VERSIONS = Path(__file__).resolve().parents[3] / "infra" / "alembic" / "versions"

#: The move, then the correction to it, in the order alembic runs them.
#:
#: Both, because they are one operation as far as any database that has not
#: migrated yet is concerned — and because the property the second one
#: restores is a property of the pair. See
#: `c7e35a91d268_a_migration_must_not_make_anything_speak`.
MIGRATIONS = (
    VERSIONS / "b6d24e8f1a07_reminders_become_obligations.py",
    VERSIONS / "c7e35a91d268_a_migration_must_not_make_anything_speak.py",
)


def _load(path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _apply(sync_connection: Any) -> None:
    """Run `upgrade()` with a real alembic operations context.

    The same arrangement `env.py` uses: alembic here runs against the async
    engine and hands the migration a sync-facing connection through
    `run_sync`, so `op.get_bind()` inside the migration is exactly what it
    is in production.
    """
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    context = MigrationContext.configure(sync_connection)
    with Operations.context(context):
        for path in MIGRATIONS:
            _load(path).upgrade()


async def migrate() -> None:
    engine = create_async_engine(TEST_DATABASE_URL)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(_apply)
    finally:
        await engine.dispose()


async def a_legacy_reminder(session: dict[str, Any], **fields: Any) -> str:
    """One row in the old table, as the old code would have written it."""
    now = dt.datetime.now(dt.UTC)
    defaults: dict[str, Any] = {
        "id": new_id(),
        "user_id": session["user"]["id"],
        "title": "Call the bank",
        "due_at": now + dt.timedelta(hours=3),
        "timezone": "Asia/Kolkata",
        "status": "pending",
        "type": "personal",
        "source": "text",
        "interval": 1,
        "by_weekday": [],
        "at_hour": 9,
        "at_minute": 0,
        "fire_count": 0,
    }
    defaults.update(fields)
    async with session_scope() as db:
        db.add(Reminder(**defaults))
    return str(defaults["id"])


async def obligation(row_id: str) -> Obligation | None:
    async with session_scope() as db:
        return await db.get(Obligation, row_id)


async def listed(
    client: AsyncClient, session: dict[str, Any], **params: Any
) -> list[dict[str, Any]]:
    response = await client.get(
        "/v1/reminders", params={"include_done": True, **params}, headers=auth_headers(session)
    )
    assert response.status_code == 200, response.text
    return list(response.json()["reminders"])


class TestNothingChangesForTheReader:
    async def test_the_same_reminder_before_and_after(self, client: AsyncClient) -> None:
        """The whole promise, in one test.

        Read through the surface on both sides of the migration, so what is
        compared is what a client would see rather than what a row contains.
        """
        me = await register(client, email="mig1@example.com")
        await a_legacy_reminder(me, title="Call the bank")

        before = await listed(client, me)
        await migrate()
        after = await listed(client, me)

        assert len(before) == 1
        assert [(r["id"], r["title"], r["status"]) for r in after] == [
            (r["id"], r["title"], r["status"]) for r in before
        ]
        assert after[0]["due_at"] == before[0]["due_at"]
        assert after[0]["timezone"] == before[0]["timezone"]
        assert after[0]["type"] == before[0]["type"]

    async def test_the_id_is_the_same_id(self, client: AsyncClient) -> None:
        """The most important line in the migration.

        Phones hold reminder ids — in scheduled local notifications, in
        alarm state, in a notification payload somebody is about to tap.
        Fresh ids would orphan all of it: alarms matching no row, taps
        opening nothing.
        """
        me = await register(client, email="mig2@example.com")
        legacy = await a_legacy_reminder(me)

        await migrate()

        moved = await obligation(legacy)
        assert moved is not None
        assert moved.id == legacy
        # And the surface still answers on it.
        one = await client.get(f"/v1/reminders/{legacy}", headers=auth_headers(me))
        assert one.status_code == 200
        assert one.json()["id"] == legacy

    async def test_the_row_it_came_from_is_still_there(self, client: AsyncClient) -> None:
        """This migration only inserts.

        Rolling back is dropping what it added rather than restoring what it
        removed, and until stage 7 every obligation can be checked against
        the reminder it was made from.
        """
        me = await register(client, email="mig3@example.com")
        legacy = await a_legacy_reminder(me)

        await migrate()

        async with session_scope() as db:
            original = await db.get(Reminder, legacy)
        assert original is not None
        moved = await obligation(legacy)
        assert moved is not None
        assert moved.source_id == legacy
        assert moved.source_kind == "reminder"

    async def test_running_it_twice_moves_nothing_twice(self, client: AsyncClient) -> None:
        # A migration that is retried, or a branch that is re-migrated.
        me = await register(client, email="mig4@example.com")
        await a_legacy_reminder(me)

        await migrate()
        await migrate()

        assert len(await listed(client, me)) == 1


class TestWhatEachStatusBecomes:
    async def test_pending_becomes_a_promise_that_is_scheduled(self, client: AsyncClient) -> None:
        """And `next_reminder_at` is the moment itself.

        That column is what the sweep looks at, so a null there is a
        reminder that never goes off again — the quietest possible way for
        this migration to be wrong.
        """
        me = await register(client, email="mig5@example.com")
        legacy = await a_legacy_reminder(me)

        await migrate()

        moved = await obligation(legacy)
        assert moved is not None
        assert moved.state == "promised"
        assert moved.trigger == "time"
        assert moved.next_reminder_at == moved.deadline_at
        assert moved.paused_at is None

    async def test_paused_keeps_its_state_and_records_the_hold(self, client: AsyncClient) -> None:
        me = await register(client, email="mig6@example.com")
        legacy = await a_legacy_reminder(me, status="paused", freq="daily")

        await migrate()

        moved = await obligation(legacy)
        assert moved is not None
        assert moved.state == "promised"
        assert moved.paused_at is not None
        # Nothing scheduled while it is held.
        assert moved.next_reminder_at is None
        shown = await client.get(f"/v1/reminders/{legacy}", headers=auth_headers(me))
        assert shown.json()["status"] == "paused"

    async def test_completed_stays_completed(self, client: AsyncClient) -> None:
        me = await register(client, email="mig7@example.com")
        done_at = dt.datetime.now(dt.UTC) - dt.timedelta(hours=1)
        legacy = await a_legacy_reminder(me, status="completed", completed_at=done_at)

        await migrate()

        moved = await obligation(legacy)
        assert moved is not None
        assert moved.state == "completed"
        assert moved.completed_at == done_at
        assert moved.closed_at is not None
        assert moved.next_reminder_at is None

    async def test_cancelled_stays_cancelled_and_not_completed(self, client: AsyncClient) -> None:
        """The distinction three bugs have already been about.

        "I called this off" must not become "I did it": the first must never
        be counted as work delivered.
        """
        me = await register(client, email="mig8@example.com")
        legacy = await a_legacy_reminder(me, status="cancelled")

        await migrate()

        moved = await obligation(legacy)
        assert moved is not None
        assert moved.state == "cancelled"
        assert moved.completed_at is None

    async def test_a_deleted_reminder_stays_deleted(self, client: AsyncClient) -> None:
        # Off every list before, off every list after.
        me = await register(client, email="mig9@example.com")
        legacy = await a_legacy_reminder(
            me, deleted_at=dt.datetime.now(dt.UTC) - dt.timedelta(days=1)
        )

        await migrate()

        moved = await obligation(legacy)
        assert moved is not None
        assert moved.deleted_at is not None
        assert await listed(client, me) == []


class TestTheRuleSurvives:
    async def test_a_repeat_keeps_every_part_of_its_rule(self, client: AsyncClient) -> None:
        me = await register(client, email="mig10@example.com")
        legacy = await a_legacy_reminder(
            me,
            title="Standup",
            freq="weekly",
            interval=2,
            by_weekday=[0, 2],
            at_hour=8,
            at_minute=30,
        )

        await migrate()

        moved = await obligation(legacy)
        assert moved is not None
        assert (moved.freq, moved.interval, moved.by_weekday) == ("weekly", 2, [0, 2])
        assert (moved.at_hour, moved.at_minute) == (8, 30)
        shown = await client.get(f"/v1/reminders/{legacy}", headers=auth_headers(me))
        rule = shown.json()["recurrence"]
        assert rule["freq"] == "weekly"
        assert rule["interval"] == 2
        assert rule["by_weekday"] == [0, 2]
        assert rule["label"]

    async def test_a_one_off_does_not_acquire_one(self, client: AsyncClient) -> None:
        me = await register(client, email="mig11@example.com")
        legacy = await a_legacy_reminder(me)

        await migrate()

        moved = await obligation(legacy)
        assert moved is not None
        assert moved.freq is None
        shown = await client.get(f"/v1/reminders/{legacy}", headers=auth_headers(me))
        assert shown.json()["recurrence"] is None


class TestTheRestOfTheRow:
    async def test_the_provenance_comes_across(self, client: AsyncClient) -> None:
        """Including the words it came from.

        `source_transcript` becomes `evidence`, which is where "why am I
        being reminded about this" is answered for every other row in the
        table.
        """
        me = await register(client, email="mig12@example.com")
        legacy = await a_legacy_reminder(
            me,
            source="voice",
            language="te-IN",
            source_transcript="Remind me to call the bank at three",
            type="follow_up",
            fire_count=2,
            last_fired_at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=2),
        )

        await migrate()

        moved = await obligation(legacy)
        assert moved is not None
        assert moved.source == "voice"
        assert moved.language == "te-IN"
        assert moved.evidence == "Remind me to call the bank at three"
        assert moved.reminder_type == "follow_up"
        assert moved.fire_count == 2
        assert moved.last_nag_at is not None
        shown = (await client.get(f"/v1/reminders/{legacy}", headers=auth_headers(me))).json()
        assert shown["source"] == "voice"
        assert shown["language"] == "te-IN"
        assert shown["type"] == "follow_up"
        assert shown["fire_count"] == 2
        assert shown["last_fired_at"] is not None

    async def test_when_it_was_set_is_not_rewritten(self, client: AsyncClient) -> None:
        # "When did I set this" is a question people ask, and a migration
        # that stamped today would answer it wrongly for every old row.
        me = await register(client, email="mig13@example.com")
        long_ago = dt.datetime.now(dt.UTC) - dt.timedelta(days=200)
        legacy = await a_legacy_reminder(me, created_at=long_ago, updated_at=long_ago)

        await migrate()

        moved = await obligation(legacy)
        assert moved is not None
        assert moved.created_at == long_ago

    async def test_it_belongs_to_one_person_and_nobody_else(self, client: AsyncClient) -> None:
        """A migrated reminder acquires no second party.

        No assigner, nobody waiting, no conversation — which is also what
        stops it appearing in somebody else's Theirs view.
        """
        mine = await register(client, email="mig14a@example.com")
        theirs = await register(client, email="mig14b@example.com")
        legacy = await a_legacy_reminder(mine)

        await migrate()

        moved = await obligation(legacy)
        assert moved is not None
        assert moved.assigner_id is None
        assert moved.waiting_ids == []
        assert moved.conversation_id is None
        assert await listed(client, theirs) == []


class TestWhatIsLeftBehind:
    async def test_a_reminder_from_a_chat_message_does_not_move(self, client: AsyncClient) -> None:
        """The old assist engine's rows stay where they are.

        They are already excluded from the merged views — the same
        commitments the obligation engine records, and showing both would
        show one promise twice. Moving them would mean deciding what to do
        about that duplication in the middle of a storage change, so stage 7
        retires that engine and its rows together.
        """
        me = await register(client, email="mig15@example.com")
        async with session_scope() as db:
            from toktok.db.models import Conversation, Message

            conversation = Conversation(id=new_id(), type="direct", created_by_id=me["user"]["id"])
            db.add(conversation)
            await db.flush()
            message = Message(
                id=new_id(),
                conversation_id=conversation.id,
                sender_id=me["user"]["id"],
                seq=1,
                type="text",
                body="I will call the bank",
            )
            db.add(message)
            await db.flush()
            message_id = message.id
        legacy = await a_legacy_reminder(me, source_message_id=message_id)

        await migrate()

        assert await obligation(legacy) is None
        async with session_scope() as db:
            assert await db.get(Reminder, legacy) is not None


class TestItDoesNotMakeAnythingSpeak:
    """The rule the first migration broke, and the reason for the second.

    Eight of the twenty-eight rows in production were overdue and had fired
    weeks ago — still `pending`, sitting in Overdue, deliberately silent. The
    old sweep kept them quiet by comparing `last_fired_at` against `due_at`.
    Giving them a reminder time in the past woke all eight at once.

    Nothing reached anybody, because none of those accounts had a registered
    device. That is luck and not design, which is what these assert.
    """

    async def test_a_reminder_that_already_fired_stays_silent(self, client: AsyncClient) -> None:
        me = await register(client, email="quiet1@example.com")
        fired = dt.datetime.now(dt.UTC) - dt.timedelta(days=30)
        legacy = await a_legacy_reminder(
            me,
            title="Rang last month",
            due_at=fired,
            last_fired_at=fired + dt.timedelta(minutes=1),
            fire_count=1,
        )

        await migrate()

        moved = await obligation(legacy)
        assert moved is not None
        # Still outstanding, still completable — and scheduled for nothing.
        assert moved.state == "promised"
        assert moved.next_reminder_at is None
        shown = await client.get(f"/v1/reminders/{legacy}", headers=auth_headers(me))
        assert shown.json()["status"] == "pending"

    async def test_one_that_has_not_fired_yet_is_still_armed(self, client: AsyncClient) -> None:
        # The other half: a reminder set for later must still go off.
        me = await register(client, email="quiet2@example.com")
        legacy = await a_legacy_reminder(me, due_at=dt.datetime.now(dt.UTC) + dt.timedelta(hours=4))

        await migrate()

        moved = await obligation(legacy)
        assert moved is not None
        assert moved.next_reminder_at == moved.deadline_at

    async def test_one_overdue_that_never_fired_is_still_armed(self, client: AsyncClient) -> None:
        """Late beats lost.

        A reminder whose moment passed while the worker was down has not had
        its say, so it still gets one. The test is `last_fired_at`, not
        whether the deadline is in the past.
        """
        me = await register(client, email="quiet3@example.com")
        legacy = await a_legacy_reminder(
            me,
            due_at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=2),
            last_fired_at=None,
            fire_count=0,
        )

        await migrate()

        moved = await obligation(legacy)
        assert moved is not None
        assert moved.next_reminder_at == moved.deadline_at

    async def test_a_deleted_row_is_scheduled_for_nothing(self, client: AsyncClient) -> None:
        me = await register(client, email="quiet4@example.com")
        legacy = await a_legacy_reminder(
            me,
            due_at=dt.datetime.now(dt.UTC) + dt.timedelta(hours=4),
            deleted_at=dt.datetime.now(dt.UTC),
        )

        await migrate()

        moved = await obligation(legacy)
        assert moved is not None
        assert moved.next_reminder_at is None

    async def test_a_row_somebody_has_acted_on_is_left_alone(self, client: AsyncClient) -> None:
        """The limit on what the correction touches.

        Undoing a person's own action to tidy up after a migration would be
        worse than the bug. `nag_count` is the test: the trigger firing does
        not increment it, the first nag does.
        """
        me = await register(client, email="quiet5@example.com")
        fired = dt.datetime.now(dt.UTC) - dt.timedelta(days=30)
        legacy = await a_legacy_reminder(
            me, due_at=fired, last_fired_at=fired + dt.timedelta(minutes=1)
        )
        await migrate()
        async with session_scope() as db:
            row = await db.get(Obligation, legacy)
            assert row is not None
            row.state = "nagging"
            row.nag_count = 2
            row.next_reminder_at = dt.datetime.now(dt.UTC) + dt.timedelta(minutes=15)

        await migrate()

        moved = await obligation(legacy)
        assert moved is not None
        assert moved.state == "nagging"
        assert moved.nag_count == 2

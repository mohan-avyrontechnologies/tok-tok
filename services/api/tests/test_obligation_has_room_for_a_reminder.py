"""Room for a reminder.

Item 7, stage 4a. `/v1/reminders` is about to read and write obligations, and
the condition on the whole exercise is that no client breaks — so every field
`ReminderOut` carries needs somewhere truthful to come from. Four did not.

These tests are deliberately about the *table*, not about the facade. A
column that silently accepts a ninth reminder type, or that defaults a
manner nobody stated, is a facade bug that would show up later as a screen
going empty — and this is the cheap place to catch it.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.exc import IntegrityError

from tests.conftest import register
from toktok.core.ids import new_id
from toktok.db.models import Obligation
from toktok.db.session import session_scope
from toktok.modules.obligations.service import ObligationService

pytestmark = pytest.mark.integration

#: The eight the app's own category filters read. Nothing server-side
#: branches on them, which is why they need a test of their own.
REMINDER_TYPES = (
    "personal",
    "reply_required",
    "follow_up",
    "promise",
    "deadline",
    "meeting",
    "task",
    "recurring",
)


async def a_task(session: dict[str, Any], **fields: Any) -> str:
    async with session_scope() as db:
        created = await ObligationService(db).create(
            kind="promise",
            owner_id=session["user"]["id"],
            assigner_id=None,
            task="call the bank",
            source_kind="recording",
            source_id=new_id(),
            deadline_at=dt.datetime.now(dt.UTC) + dt.timedelta(hours=1),
        )
        assert created is not None
        for name, value in fields.items():
            setattr(created, name, value)
        return created.id


async def row(obligation_id: str) -> Obligation:
    async with session_scope() as db:
        found = await db.get(Obligation, obligation_id)
        assert found is not None
        return found


class TestWhatExistingRowsSay:
    async def test_they_claim_nothing_they_were_not_told(self, client: AsyncClient) -> None:
        """Null, not a default.

        A reminder type on a task extracted from a meeting would be an
        invention — nobody chose it — and "personal" would be the wrong
        invention for a task somebody else asked for. Same for the manner:
        a row that does not know whether it was typed or spoken should say
        so rather than claim "text".
        """
        me = await register(client, email="room1@example.com")

        task = await row(await a_task(me))

        assert task.reminder_type is None
        assert task.source is None
        assert task.language is None

    async def test_nothing_has_fired_yet(self, client: AsyncClient) -> None:
        me = await register(client, email="room2@example.com")

        task = await row(await a_task(me))

        assert task.fire_count == 0


class TestTheTaxonomyIsClosed:
    @pytest.mark.parametrize("reminder_type", REMINDER_TYPES)
    async def test_every_word_the_app_filters_on_is_storable(
        self, client: AsyncClient, reminder_type: str
    ) -> None:
        me = await register(client, email=f"room3-{reminder_type}@example.com")

        task = await row(await a_task(me, reminder_type=reminder_type))

        assert task.reminder_type == reminder_type

    async def test_and_a_ninth_is_not(self, client: AsyncClient) -> None:
        """Checked in the database, because the client's filters are literal.

        A reminder type the app has no case for is a row that appears in no
        category — present in the list, invisible under every tab.
        """
        me = await register(client, email="room4@example.com")
        task = await a_task(me)

        with pytest.raises(IntegrityError):
            async with session_scope() as db:
                found = await db.get(Obligation, task)
                assert found is not None
                found.reminder_type = "errand"

    @pytest.mark.parametrize("manner", ["text", "voice"])
    async def test_typed_or_spoken(self, client: AsyncClient, manner: str) -> None:
        me = await register(client, email=f"room5-{manner}@example.com")

        task = await row(await a_task(me, source=manner))

        assert task.source == manner

    async def test_and_nothing_else(self, client: AsyncClient) -> None:
        me = await register(client, email="room6@example.com")
        task = await a_task(me)

        with pytest.raises(IntegrityError):
            async with session_scope() as db:
                found = await db.get(Obligation, task)
                assert found is not None
                found.source = "telepathy"


class TestWhereAReminderComesFrom:
    async def test_a_reminder_is_a_source_like_the_others(self, client: AsyncClient) -> None:
        """What the facade will select on.

        Without it, `/v1/reminders` would have to show every obligation in
        the table — including the ones somebody else assigned — or guess from
        the absence of an assigner, which is also true of a promise somebody
        made to themselves in a meeting.
        """
        me = await register(client, email="room7@example.com")

        async with session_scope() as db:
            created = await ObligationService(db).create(
                kind="promise",
                owner_id=me["user"]["id"],
                assigner_id=None,
                task="call the bank",
                source_kind="reminder",
                source_id=new_id(),
                deadline_at=dt.datetime.now(dt.UTC) + dt.timedelta(hours=1),
                reminder_type="personal",
                source="text",
            )
            assert created is not None
            task = created.id

        stored = await row(task)
        assert stored.source_kind == "reminder"
        assert stored.reminder_type == "personal"
        assert stored.source == "text"

    async def test_an_unknown_source_is_still_refused(self, client: AsyncClient) -> None:
        # The constraint was widened by one word, not opened.
        me = await register(client, email="room8@example.com")
        task = await a_task(me)

        with pytest.raises(IntegrityError):
            async with session_scope() as db:
                found = await db.get(Obligation, task)
                assert found is not None
                found.source_kind = "telegram"

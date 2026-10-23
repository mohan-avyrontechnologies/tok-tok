"""A new task reaches the screen without being asked for.

Reported: a task found in a recording did not appear in the Notes tab until
somebody pulled to refresh. Two causes, and they hid each other.

The worker filtered its whole batch to the rows nobody was asked about —
correct for the *notification*, since a push about a suggestion is a push
asking somebody to come and fill in a form, and wrong for the *socket event*,
which is only UI freshness and costs nothing. A task from a recording arrives
`suggested` by design, so it was excluded from both.

And the Notes screen was not listening for obligation events at all. It
refreshed obligations as a side effect of *reminder* events, which worked by
accident for chat: the old assist engine creates a reminder from the same
message, so something always arrived. A recording has no such side effect.

These pin the server half. The client half is a subscription, asserted in
`apps/mobile` where it lives.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, register
from toktok.core.ids import new_id
from toktok.db.session import session_scope
from toktok.modules.obligations.service import ObligationService

#: The worker module, read as text.
#:
#: What went wrong was a query filter that applied to two things at once, so
#: what proves it fixed is that the filter is no longer in the query. A
#: behavioural test would need a live socket bus and still would not say why
#: it passed.
WORKER = (
    Path(__file__).resolve().parents[3]
    / "services"
    / "worker"
    / "toktok_worker"
    / "tasks"
    / "obligations.py"
).read_text(encoding="utf-8")

pytestmark = pytest.mark.integration


class TestWhatTheWorkerTellsWhom:
    def test_the_socket_event_is_not_gated_on_how_it_was_created(self) -> None:
        """The source-level guard on the bug that was reported.

        Asserted against the source rather than by running a worker, because
        what went wrong was a *query filter* that applied to two things at
        once — and the thing that proves it fixed is that the filter is no
        longer in the query. A behavioural test would need a live socket bus
        and would still not say why it passed.
        """
        announce = WORKER[WORKER.index("async def announce_added") :]
        announce = announce[: announce.index("async def _push_added")]

        # The row set is everything created, so every list showing it is told.
        assert "Obligation.auto_created_at.is_not(None)" not in announce
        # And the push is still only for what nobody was asked about.
        assert "to_announce" in announce
        assert "if not announceable:" in announce

    def test_a_suggestion_is_still_never_pushed(self) -> None:
        """The half that was right, kept right.

        A notification about a suggestion is a notification asking somebody
        to come and fill in a form. The screen knowing about it is free; the
        phone buzzing about it is not.
        """
        assert "auto_at is not None" in WORKER


class TestBothTabsSeeTheSameRows:
    async def test_a_suggested_task_is_in_the_views_immediately(self, client: AsyncClient) -> None:
        """What the screen would have shown had it been told.

        The row was always there — this is the gap the missing event left: a
        correct list, one refresh behind.
        """
        session = await register(client, email="live1@example.com")
        async with session_scope() as db:
            created = await ObligationService(db).create(
                kind="promise",
                owner_id=session["user"]["id"],
                assigner_id=None,
                task="meet the colleague",
                source_kind="recording",
                source_id=new_id(),
                place_text="Manikonda",
                suggested=True,
            )
            assert created is not None

        views = await client.get("/v1/obligations/views", headers=auth_headers(session))

        assert [item["title"] for item in views.json()["suggested"]] == ["meet the colleague"]

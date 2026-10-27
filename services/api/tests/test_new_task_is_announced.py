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

    def test_only_what_nobody_was_asked_about_is_pushed(self) -> None:
        """The half that was right, kept right — on the other axis.

        The filter is `auto_created_at`, not the state. Telling somebody
        about a task they typed themselves is noise; telling them about one
        the product created is the trade that makes creating it acceptable.

        This used to read as "a suggestion is never pushed", which was right
        when a suggestion meant a model's guess about your own task. It now
        means a task somebody else's recording put on your list, and that is
        the one row most needing a notification — it is the only one that
        asks you a question, and it is the only notification it will ever
        produce.
        """
        assert "auto_at is not None" in WORKER

    def test_the_notification_asks_rather_than_informs_when_it_is_waiting(self) -> None:
        """ "Added to your tasks" is a claim of ownership.

        For a row waiting on somebody's Accept it is not true yet, and the
        difference matters more than wording: this is the *only* notification
        such a row ever sends. Nothing nudges it and nothing escalates it, so
        if this one does not read as a question, the question is never asked.
        """
        push = WORKER[WORKER.index("async def _push_added") :]

        assert "machine.PROPOSED" in push
        assert "Needs your answer" in push

    def test_it_opens_a_view_the_row_is_actually_in(self) -> None:
        """The dead end this had, and it defeated the whole notification.

        Every announcement deep-linked to Today. An unanswered row is
        deliberately absent from Today — it is not live, and Today is what
        needs you now — so tapping the one notification whose purpose was to
        get an answer opened a list with no question in it.
        """
        push = WORKER[WORKER.index("async def _push_added") :]

        assert '"view": "mine" if asking else "today"' in push


class TestBothTabsSeeTheSameRows:
    async def test_a_new_task_is_in_the_views_immediately(self, client: AsyncClient) -> None:
        """What the screen would have shown had it been told.

        The row was always there — this is the gap the missing event left: a
        correct list, one refresh behind.

        It used to read the `suggested` bucket, which is empty for everybody
        now: a task about the person who recorded it is created live and
        lands in Mine. The bucket it was asserting on is kept only so an
        older client still parses the response.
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
                auto=True,
            )
            assert created is not None

        views = await client.get("/v1/obligations/views", headers=auth_headers(session))

        assert [item["title"] for item in views.json()["mine"]] == ["meet the colleague"]
        assert views.json()["suggested"] == []

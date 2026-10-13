"""What a page of messages costs to assemble.

A chat was taking fifteen to thirty seconds to open on a phone. Most of that
turned out to be the hosting plan — a free instance that sleeps, measured at
72 seconds to answer its first request — but underneath it was a real defect
that no amount of plan would have hidden for long.

``_to_out_full`` asks for one message's attachments, its commitment mark and
its voice note in three separate queries. That is right for one message and
wrong for forty, and the page endpoint called it in a loop. Measured against
a real schema before the fix:

    limit=1    6 queries     24ms
    limit=10  24 queries     30ms
    limit=40  84 queries    101ms

Eighty-four round trips to open a chat. Each one is a single indexed row —
the work was never expensive, it was simply asked for one message at a time
— so the cost is entirely latency, and it multiplies by however far away the
database is. On a developer's machine that is a millisecond. On a small
instance talking to a managed Postgres it is not.

After, flat at six whatever the page size.

The number these pin is the query *count*, not the duration. A duration test
would pass on an idle laptop and fail on a loaded one, telling you about the
machine rather than the code; a count is a property of the code and is the
thing that regressed.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import event

from toktok.config import get_settings
from toktok.db.session import init_engine

from .conftest import auth_headers, open_direct, register, requires_infra, send

SERVICE_SOURCE = (
    Path(__file__).resolve().parents[1] / "toktok" / "modules" / "messages" / "service.py"
).read_text(encoding="utf-8")


class TestThePageIsAssembledInBulk:
    def test_history_does_not_call_the_single_message_path_in_a_loop(self) -> None:
        """The shape of the bug, pinned where it can be seen without a database.

        `[await self._to_out_full(m) for m in rows]` reads so naturally that
        it survived review; what it says is "two more queries per message".
        """
        history = SERVICE_SOURCE.split("async def history")[1].split(chr(10) + "    async def ")[0]
        assert "_to_out_many" in history, "the page is no longer assembled in bulk"
        assert "_to_out_full(m) for m in" not in history, (
            "the page is back to one round trip per message per attached thing"
        )

    def test_the_bulk_path_queries_by_the_whole_page(self) -> None:
        bulk = SERVICE_SOURCE.split("async def _to_out_many")[1].split(chr(10) + "    async def ")[
            0
        ]
        # `.in_(ids)` is the whole difference. Three of them: attachments,
        # commitment marks, voice notes.
        assert bulk.count(".in_(") >= 3, "something is still fetched one message at a time"

    def test_single_message_callers_keep_their_own_path(self) -> None:
        # `send` and `edit` return one message and should not pay for a bulk
        # loader. Deleting `_to_out_full` would be the obvious tidy-up and
        # the wrong one.
        assert "async def _to_out_full" in SERVICE_SOURCE


@pytest.mark.integration
class TestTheCostDoesNotGrowWithThePage:
    async def test_a_page_costs_the_same_however_many_messages_it_holds(
        self, client: AsyncClient
    ) -> None:
        """The property, through the real endpoint.

        Identical counts, not merely "fewer". A page that still grows — even
        gently — is the same defect with a smaller constant, and it returns
        the first time somebody hangs another thing off a message.
        """
        requires_infra()
        me = await register(client, email="pagecost@example.com", display_name="Page Cost")
        them = await register(client, email="pagecost2@example.com", display_name="Other")
        conversation = await open_direct(client, me, them["user"]["id"])

        for index in range(12):
            response = await send(client, me, conversation["id"], f"page cost probe {index}")
            assert response.status_code == 201, response.text

        counted = {"queries": 0}
        # `init_engine` returns the existing engine when one is already
        # built, which it is by the time a request has been served.
        engine = init_engine(get_settings()).sync_engine

        @event.listens_for(engine, "after_cursor_execute")
        def _count(*args: object, **kwargs: object) -> None:
            counted["queries"] += 1

        try:
            counts = []
            for limit in (1, 12):
                counted["queries"] = 0
                page = await client.get(
                    f"/v1/conversations/{conversation['id']}/messages",
                    params={"limit": limit},
                    headers=auth_headers(me),
                )
                assert page.status_code == 200, page.text
                assert len(page.json()["messages"]) == limit
                counts.append(counted["queries"])
        finally:
            event.remove(engine, "after_cursor_execute", _count)

        one, twelve = counts
        assert one == twelve, f"a 12-message page costs {twelve} queries where one costs {one}"


class TestTheQueueIsNotReconnectedPerJob:
    def test_the_pool_is_shared(self) -> None:
        """Three jobs follow every message; they used to be three connections.

        `enqueue` built and tore down a Redis pool per call, and
        `after_message_sent` queues push, translation and commitment reading
        — so each send paid three TCP connects and handshakes before its
        response could be returned. Measured against a Redis on the same
        machine: 31.1ms, against 5.6ms with one pool. Across a network hop
        it is larger, and it sits directly in the path of "send feels slow".
        """
        source = (Path(__file__).resolve().parents[1] / "toktok" / "jobs.py").read_text(
            encoding="utf-8"
        )
        enqueue = source.split("async def enqueue")[1]
        assert "create_pool" not in enqueue, "a connection is still built per job"
        assert "_queue()" in enqueue

    def test_a_broken_pool_is_dropped_rather_than_reused(self) -> None:
        # A Redis restart leaves every borrowed connection dead. Keeping the
        # pool would turn one outage into permanent silence from the queue,
        # which is worse than the per-call connecting this replaced.
        source = (Path(__file__).resolve().parents[1] / "toktok" / "jobs.py").read_text(
            encoding="utf-8"
        )
        enqueue = source.split("async def enqueue")[1]
        assert "close_queue()" in enqueue

    def test_it_is_let_go_of_on_shutdown(self) -> None:
        main = (Path(__file__).resolve().parents[1] / "toktok" / "main.py").read_text(
            encoding="utf-8"
        )
        assert re.search(r"await close_queue\(\)", main)


class TestEveryRequestIsTimed:
    def test_it_does_not_run_the_app_in_another_task(self) -> None:
        """`@app.middleware("http")` broke ten integration tests.

        That decorator builds a `BaseHTTPMiddleware`, which runs the rest of
        the application in a separate anyio task and streams the response
        back through a memory stream. With it installed, sending a message
        and reading it back answered "that conversation does not exist" — the
        request's transaction no longer settled before the next request
        began. Measuring a duration needs no second task, and something whose
        whole purpose is to observe must not change what it observes.
        """
        source = (Path(__file__).resolve().parents[1] / "toktok" / "api" / "timing.py").read_text(
            encoding="utf-8"
        )
        # Matched as a decorator at the start of a line, not anywhere in
        # the file — the docstring names it in order to explain why it is
        # not used, and a substring check reads that as the thing itself.
        assert not re.search(r"^\s*@app\.middleware", source, re.M)
        assert "class TimingMiddleware" in source
        assert "add_middleware(TimingMiddleware)" in source

    def test_the_log_carries_what_the_next_question_needs(self) -> None:
        """There were no durations in the logs at all when this was asked for.

        Every number in the investigation had to be taken from outside,
        which measures the phone's network as well and cannot say which part
        of a request was slow.
        """
        source = (Path(__file__).resolve().parents[1] / "toktok" / "api" / "timing.py").read_text(
            encoding="utf-8"
        )
        for field in ("total_ms", "db_ms", "queries", "route"):
            assert field in source, f"a request log without {field} cannot answer the next question"

    def test_it_groups_by_route_template_not_by_path(self) -> None:
        # `/v1/conversations/{conversation_id}/messages` groups every
        # conversation together. The filled-in path would scatter one
        # endpoint across thousands of strings and make an average
        # impossible.
        source = (Path(__file__).resolve().parents[1] / "toktok" / "api" / "timing.py").read_text(
            encoding="utf-8"
        )
        assert 'scope.get("route")' in source

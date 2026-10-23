"""Obligations on the wire, and whose quiet hours the sweep obeys.

Two pieces of Phase 2 meet here, and both are infrastructure for a delivery
path that does not exist yet — which is exactly why they are tested now rather
than alongside it. A socket contract and a policy lookup are cheap to get right
in isolation and expensive to debug through a notification.

**The events.** `obligation:due` and `obligation:changed` are deliberately not
`reminder:due` and `reminder:changed` reused. An obligation has a state, a
counterparty and a `role` that decides what the same row *means* to the person
reading it — the owner is being asked to do something, the person waiting is
being told it is late. Nothing about a reminder has that shape.

`obligation:changed` takes a list of people where the reminder version takes
one, and that is the whole difference: a completion that refreshed only the
owner's screen would leave the person waiting still chasing something already
done.

**The policy.** The sweep used to construct `machine.Policy()` three times per
row — the defaults, for everybody. It now resolves one policy per owner from a
single query, which is both the per-user quiet hours working and the lookup
delivery will need. The N+1 that the obvious implementation would have is the
thing worth asserting, because the sweep is the only pass in the product that
touches an unbounded number of people.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pydantic
import pytest

from toktok.core import obligations as machine
from toktok.realtime.events import (
    SERVER_EVENT_PAYLOADS,
    ObligationChangedPayload,
    ObligationDuePayload,
    ServerEvent,
)


class Recorder:
    """A stand-in for the socket server that remembers what was emitted."""

    def __init__(self) -> None:
        self.emitted: list[tuple[str, dict[str, Any], str | None]] = []

    async def emit(
        self, event: str, data: dict[str, Any] | None = None, *, room: str | None = None, **_: Any
    ) -> None:
        self.emitted.append((event, data or {}, room))

    @property
    def rooms(self) -> list[str | None]:
        return [room for _, _, room in self.emitted]


class TestTheContract:
    def test_both_events_are_registered_for_the_generator(self) -> None:
        """`SERVER_EVENT_PAYLOADS` is what the TypeScript clients come from.

        An event in the enum but not in the map compiles here and does not
        exist for any client, which is a silent half-shipped feature.
        """
        assert SERVER_EVENT_PAYLOADS[ServerEvent.OBLIGATION_DUE] is ObligationDuePayload
        assert SERVER_EVENT_PAYLOADS[ServerEvent.OBLIGATION_CHANGED] is ObligationChangedPayload

    def test_every_server_event_has_a_payload(self) -> None:
        missing = [event for event in ServerEvent if event not in SERVER_EVENT_PAYLOADS]
        assert missing == [], missing

    def test_the_event_names_are_namespaced_like_the_others(self) -> None:
        assert ServerEvent.OBLIGATION_DUE.value == "obligation:due"
        assert ServerEvent.OBLIGATION_CHANGED.value == "obligation:changed"

    def test_an_unknown_field_is_refused(self) -> None:
        """`extra="forbid"` on every payload: a client cannot come to depend on
        a field the server did not mean to send."""
        with pytest.raises(pydantic.ValidationError):
            # Built from a dict so mypy does not reject the point of the test:
            # a field the model forbids is a runtime failure by design.
            ObligationChangedPayload.model_validate(
                {
                    "obligation_id": "o1",
                    "change": "completed",
                    "state": "completed",
                    "surprise": True,
                }
            )

    def test_the_change_vocabulary_is_the_state_machines_own(self) -> None:
        """Rather than a second set of words that could drift from the first.

        This spot-checked six events until item 7, and so did not notice
        `occurrence_completed` being added to the machine without a line in
        `ObligationChange` — precisely the gap the payload's own docstring
        warns about: a missing value is a validation error raised inside the
        broadcast, after the work has committed.

        The full check is in `test_obligation_pause.py`, where it can carry
        the list of events that are deliberately *not* broadcast and the
        reason for each. It cannot be a plain subset assertion: the sweep's
        events are reported as the state they produce, not as themselves.
        """
        allowed = set(ObligationChangedPayload.model_fields["change"].annotation.__args__)  # type: ignore[union-attr]
        events = set(machine.Event.__args__)  # type: ignore[attr-defined]
        for event in ("accepted", "promised", "declined", "completed", "cancelled", "reassigned"):
            assert event in allowed, event
            assert event in events, event
        # And the three the sweep reports, which are states rather than events:
        # a row that became overdue did not have "overdue" done to it.
        for state in ("due_soon", "overdue", "abandoned", "unacknowledged"):
            assert state in allowed, state
            assert state in machine.STATES, state


class TestBroadcastDue:
    async def test_it_goes_to_one_persons_room_and_nowhere_else(self) -> None:
        from toktok.realtime.broadcast import broadcast_obligation_due, user_room

        sio = Recorder()
        await broadcast_obligation_due(
            sio,
            user_id="u1",
            obligation_id="o1",
            kind="assignment",
            state="waiting_for_response",
            task="Send the deck",
            deadline_at=None,
            deadline_label="no deadline",
            role="owner",
            reason="awaiting_response",
        )
        assert sio.rooms == [user_room("u1")]
        event, body, _ = sio.emitted[0]
        assert event == "obligation:due"
        assert body["task"] == "Send the deck"
        assert body["role"] == "owner"

    async def test_the_same_row_can_be_addressed_to_the_person_waiting(self) -> None:
        """An escalation tells the assigner, not the owner — that is the point
        of it, and the only thing distinguishing the two is `role`."""
        from toktok.realtime.broadcast import broadcast_obligation_due, user_room

        sio = Recorder()
        await broadcast_obligation_due(
            sio,
            user_id="assigner",
            obligation_id="o1",
            kind="assignment",
            state="overdue",
            task="Send the deck",
            deadline_at=dt.datetime(2026, 1, 1, tzinfo=dt.UTC),
            deadline_label="Yesterday",
            role="waiting",
            reason="escalation",
            counterparty="Uday",
        )
        assert sio.rooms == [user_room("assigner")]
        _, body, _ = sio.emitted[0]
        assert body["role"] == "waiting"
        assert body["reason"] == "escalation"
        assert body["counterparty"] == "Uday"

    async def test_a_deadline_serialises_as_json(self) -> None:
        from toktok.realtime.broadcast import broadcast_obligation_due

        sio = Recorder()
        await broadcast_obligation_due(
            sio,
            user_id="u1",
            obligation_id="o1",
            kind="promise",
            state="promised",
            task="x",
            deadline_at=dt.datetime(2026, 3, 4, 17, 30, tzinfo=dt.UTC),
            deadline_label="Today - 5:30 PM",
            role="owner",
            reason="deadline_approaching",
        )
        _, body, _ = sio.emitted[0]
        assert isinstance(body["deadline_at"], str)
        assert body["deadline_at"].startswith("2026-03-04T17:30")


class TestBroadcastChanged:
    async def test_everybody_involved_is_told(self) -> None:
        from toktok.realtime.broadcast import broadcast_obligation_changed, user_room

        sio = Recorder()
        await broadcast_obligation_changed(
            sio,
            user_ids=["owner", "assigner"],
            obligation_id="o1",
            change="completed",
            state="completed",
        )
        assert sio.rooms == [user_room("owner"), user_room("assigner")]
        for event, body, _ in sio.emitted:
            assert event == "obligation:changed"
            assert body == {"obligation_id": "o1", "change": "completed", "state": "completed"}

    async def test_one_person_is_told_once(self) -> None:
        """A promise made unprompted has no assigner, and somebody who
        reassigns a task to themselves is in the list twice."""
        from toktok.realtime.broadcast import broadcast_obligation_changed

        sio = Recorder()
        await broadcast_obligation_changed(
            sio,
            user_ids=["u1", "u1", "u1"],
            obligation_id="o1",
            change="updated",
            state="accepted",
        )
        assert len(sio.emitted) == 1

    async def test_nobody_to_tell_emits_nothing(self) -> None:
        from toktok.realtime.broadcast import broadcast_obligation_changed

        sio = Recorder()
        await broadcast_obligation_changed(
            sio,
            user_ids=[],
            obligation_id="o1",
            change="updated",
            state="accepted",
        )
        assert sio.emitted == []


class TestTheAudience:
    """Who has an obligation on screen. Pure, so it is worth pinning exactly."""

    def _row(self, **overrides: Any) -> Any:
        from toktok.db.models import Obligation

        row = Obligation()
        row.id = "o1"
        row.owner_id = "owner"
        row.assigner_id = "assigner"
        row.waiting_ids = []
        row.state = "accepted"
        for key, value in overrides.items():
            setattr(row, key, value)
        return row

    def test_owner_assigner_and_waiters(self) -> None:
        from toktok.modules.obligations.router import _audience

        people = _audience(self._row(waiting_ids=["watcher"]))
        assert set(people) == {"owner", "assigner", "watcher"}

    def test_a_promise_has_no_assigner(self) -> None:
        from toktok.modules.obligations.router import _audience

        assert _audience(self._row(assigner_id=None)) == ["owner"]

    def test_the_actor_is_included_even_if_otherwise_uninvolved(self) -> None:
        """`complete` is deliberately open to either party, and a reassignment
        is done by somebody who may be about to stop being involved."""
        from toktok.modules.obligations.router import _audience

        people = _audience(self._row(assigner_id=None), actor_id="somebody_else")
        assert people == ["owner", "somebody_else"]

    def test_no_duplicates_and_order_is_stable(self) -> None:
        from toktok.modules.obligations.router import _audience

        people = _audience(self._row(waiting_ids=["assigner", "owner"]), actor_id="owner")
        assert people == ["owner", "assigner"]


class TestPolicyForAPerson:
    """`core.obligations.policy_for`. Pure, and the only per-user part of Policy."""

    def test_it_replaces_only_the_quiet_window(self) -> None:
        policy = machine.policy_for(quiet_hours_enabled=True, quiet_start_hour=23, quiet_end_hour=6)
        assert (policy.quiet_start_hour, policy.quiet_end_hour) == (23, 6)
        # Everything else is the product's judgement, not a user setting.
        assert policy.max_nudges == machine.DEFAULT_POLICY.max_nudges
        assert policy.lead_times == machine.DEFAULT_POLICY.lead_times
        assert policy.overdue_steps == machine.DEFAULT_POLICY.overdue_steps

    def test_disabled_is_never_quiet_at_any_hour(self) -> None:
        policy = machine.policy_for(
            quiet_hours_enabled=False, quiet_start_hour=21, quiet_end_hour=8
        )
        for hour in range(24):
            moment = dt.datetime(2026, 1, 1, hour, tzinfo=dt.UTC)
            assert not machine.is_quiet(moment, policy), hour

    def test_enabled_is_quiet_across_midnight(self) -> None:
        policy = machine.policy_for(quiet_hours_enabled=True, quiet_start_hour=21, quiet_end_hour=8)
        quiet = [21, 22, 23, 0, 1, 7]
        loud = [8, 9, 12, 20]
        for hour in quiet:
            assert machine.is_quiet(dt.datetime(2026, 1, 1, hour, tzinfo=dt.UTC), policy), hour
        for hour in loud:
            assert not machine.is_quiet(dt.datetime(2026, 1, 1, hour, tzinfo=dt.UTC), policy), hour

    def test_a_window_inside_one_day_also_works(self) -> None:
        """Somebody who works nights. 02 to 10 does not cross midnight."""
        policy = machine.policy_for(quiet_hours_enabled=True, quiet_start_hour=2, quiet_end_hour=10)
        assert machine.is_quiet(dt.datetime(2026, 1, 1, 3, tzinfo=dt.UTC), policy)
        assert not machine.is_quiet(dt.datetime(2026, 1, 1, 23, tzinfo=dt.UTC), policy)

    def test_deferral_uses_this_persons_end_hour(self) -> None:
        policy = machine.policy_for(quiet_hours_enabled=True, quiet_start_hour=23, quiet_end_hour=6)
        moment = dt.datetime(2026, 1, 1, 2, 30, tzinfo=dt.UTC)
        assert machine.defer_past_quiet(moment, policy).hour == 6

    def test_a_disabled_window_defers_nothing(self) -> None:
        policy = machine.policy_for(
            quiet_hours_enabled=False, quiet_start_hour=23, quiet_end_hour=6
        )
        moment = dt.datetime(2026, 1, 1, 2, 30, tzinfo=dt.UTC)
        assert machine.defer_past_quiet(moment, policy) == moment

    def test_it_is_exported(self) -> None:
        assert "policy_for" in machine.__all__


PASSWORD = "a-fine-passphrase-here"


@pytest.mark.integration
class TestThePolicyLookup:
    """One query for every owner's quiet hours, not one per obligation.

    The sweep is the only pass in the product that touches an unbounded number
    of people, so resolving a policy lazily inside the loop is the one place
    where an N+1 is not a rounding error.
    """

    async def test_it_returns_a_policy_per_person(self, client: Any) -> None:
        from sqlalchemy import update

        from tests.conftest import register
        from toktok.db.models import User
        from toktok.db.session import session_scope
        from toktok.modules.obligations.engine import ObligationEngine
        from toktok.providers.stubs import StubLlmProvider

        early = await register(client, email="early@example.com", password=PASSWORD)
        night = await register(client, email="night@example.com", password=PASSWORD)
        plain = await register(client, email="plain@example.com", password=PASSWORD)

        async with session_scope() as db:
            await db.execute(
                update(User)
                .where(User.id == early["user"]["id"])
                .values(quiet_start_hour=20, quiet_end_hour=7)
            )
            await db.execute(
                update(User).where(User.id == night["user"]["id"]).values(quiet_hours_enabled=False)
            )

        async with session_scope() as db:
            engine = ObligationEngine(db, StubLlmProvider())
            policies = await engine._prefs_for(
                {early["user"]["id"], night["user"]["id"], plain["user"]["id"]}
            )

        assert policies[early["user"]["id"]].policy.quiet_start_hour == 20
        assert policies[early["user"]["id"]].policy.quiet_end_hour == 7
        # Disabled is a window of zero length, which is never quiet.
        assert not machine.is_quiet(
            dt.datetime(2026, 1, 1, 3, tzinfo=dt.UTC), policies[night["user"]["id"]].policy
        )
        # An untouched account gets the values that used to be hardcoded.
        assert policies[plain["user"]["id"]].policy.quiet_start_hour == 21
        assert policies[plain["user"]["id"]].policy.quiet_end_hour == 8

    async def test_nobody_is_no_query_at_all(self, client: Any) -> None:
        from toktok.db.session import session_scope
        from toktok.modules.obligations.engine import ObligationEngine
        from toktok.providers.stubs import StubLlmProvider

        async with session_scope() as db:
            assert await ObligationEngine(db, StubLlmProvider())._prefs_for(set()) == {}

    async def test_the_sweep_resolves_one_policy_per_owner(self, client: Any) -> None:
        """The N+1 the obvious implementation would have.

        Counted by patching the lookup rather than by watching SQL, because
        what matters is that the sweep asks once for the whole batch — the
        query count is a consequence of that, not the claim.
        """
        from tests.conftest import register
        from tests.test_obligations import NOW, an_assignment
        from toktok.config import get_settings
        from toktok.db.session import session_scope
        from toktok.modules.obligations.engine import ObligationEngine
        from toktok.providers.stubs import StubLlmProvider

        boss = await register(client, email="boss@example.com", password=PASSWORD)
        owners = [
            (await register(client, email=f"o{n}@example.com", password=PASSWORD))["user"]["id"]
            for n in range(3)
        ]
        for n, owner in enumerate(owners):
            await an_assignment(
                assigner=boss["user"]["id"], owner=owner, source_id=f"msg_sweep_{n}"
            )

        calls: list[set[str]] = []
        async with session_scope() as db:
            engine = ObligationEngine(db, StubLlmProvider())
            original = engine._prefs_for

            async def counted(user_ids: set[str]) -> dict[str, Any]:
                calls.append(set(user_ids))
                return await original(user_ids)

            engine._prefs_for = counted  # type: ignore[method-assign]
            await engine.sweep(settings=get_settings(), now=NOW + dt.timedelta(days=30))

        assert len(calls) == 1, "the sweep asked more than once"
        assert set(owners) <= calls[0]


@pytest.mark.integration
class TestTheRouterEmits:
    """Every mutation tells every device showing the row.

    Through the real endpoints with the socket server replaced, because what is
    worth asserting is that the handlers call it at all — a broadcast nobody
    invokes is the failure mode here, and no unit test of the broadcast
    function can catch it.
    """

    async def _app_with(self, recorder: Recorder) -> Any:
        from toktok.api.deps import get_sio
        from toktok.config import get_settings
        from toktok.main import create_app, sio

        settings = get_settings().model_copy(update={"run_worker_in_api": False})
        app = create_app(settings=settings, sio=sio)
        app.dependency_overrides[get_sio] = lambda: recorder
        return app

    @pytest.mark.parametrize(
        "action, body, change",
        [
            ("complete", None, "completed"),
            ("cancel", None, "cancelled"),
            ("snooze", {"minutes": 10}, "snoozed"),
        ],
    )
    async def test_each_action_emits_to_both_parties(
        self, clean_state: None, action: str, body: dict[str, Any] | None, change: str
    ) -> None:
        from asgi_lifespan import LifespanManager
        from httpx import ASGITransport, AsyncClient

        from tests.conftest import auth_headers, register
        from tests.test_obligations import an_assignment
        from toktok.realtime.broadcast import user_room

        recorder = Recorder()
        app = await self._app_with(recorder)

        async with LifespanManager(app):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as http:
                boss = await register(http, email="boss@example.com", password=PASSWORD)
                worker = await register(
                    http, email="worker@example.com", display_name="Uday", password=PASSWORD
                )
                obligation_id = await an_assignment(
                    assigner=boss["user"]["id"],
                    owner=worker["user"]["id"],
                    source_id=f"msg_emit_{action}",
                )

                response = await http.post(
                    f"/v1/obligations/{obligation_id}/{action}",
                    json=body,
                    headers=auth_headers(worker),
                )
                assert response.status_code == 200, response.text

        events = [e for e in recorder.emitted if e[0] == "obligation:changed"]
        assert events, "no obligation:changed was emitted"
        assert all(e[1]["change"] == change for e in events), events
        # Both parties, so neither is left looking at a stale row.
        assert {e[2] for e in events} == {
            user_room(worker["user"]["id"]),
            user_room(boss["user"]["id"]),
        }

    async def test_a_read_emits_nothing(self, clean_state: None) -> None:
        """Only mutations are events. A GET that broadcast would be noise."""
        from asgi_lifespan import LifespanManager
        from httpx import ASGITransport, AsyncClient

        from tests.conftest import auth_headers, register
        from tests.test_obligations import an_assignment

        recorder = Recorder()
        app = await self._app_with(recorder)

        async with LifespanManager(app):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as http:
                boss = await register(http, email="boss@example.com", password=PASSWORD)
                worker = await register(
                    http, email="worker@example.com", display_name="Uday", password=PASSWORD
                )
                obligation_id = await an_assignment(
                    assigner=boss["user"]["id"],
                    owner=worker["user"]["id"],
                    source_id="msg_emit_read",
                )

                await http.get("/v1/obligations", headers=auth_headers(worker))
                await http.get(f"/v1/obligations/{obligation_id}", headers=auth_headers(worker))
                await http.get("/v1/obligations/views", headers=auth_headers(worker))

        assert [e for e in recorder.emitted if e[0].startswith("obligation:")] == []

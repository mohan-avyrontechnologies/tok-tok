"""Reminders over HTTP, and the sweep that fires them.

Infrastructure-marked, like the rest of the suite's end-to-end tests: these
need Postgres, so they skip unless ``TOKTOK_TEST_INFRA=1`` with the
docker-compose stack up.

The tests that matter most here are the refusals — another user's reminder
being invisible, and an ambiguous phrase changing nothing. Those are the two
properties the brief is explicit about, and they are the two that a passing
"it creates a reminder" test would not notice breaking.
"""

from __future__ import annotations

import datetime as dt
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient

from tests.conftest import (
    a_zone_where_it_is_midday,
    a_zone_where_the_local_hour_is,
    auth_headers,
    register,
)

pytestmark = pytest.mark.integration


async def set_the_moment_to(reminder_id: str, moment: dt.datetime) -> None:
    """Move a reminder's firing moment, in whichever table holds it.

    Item 7, stage 4b: a reminder created through `/v1/reminders` is stored as
    an obligation, so a test that reaches for `update(Reminder)` now matches
    nothing — and the assertions that follow pass or fail for reasons that
    have nothing to do with what they are checking. This is how the passage
    of time is simulated for both storages.

    `next_reminder_at` moves with the deadline because for an obligation they
    are two different facts: the deadline is when the thing is due, and that
    column is what the sweep actually looks at.
    """
    from sqlalchemy import update

    from toktok.db.models import Obligation, Reminder
    from toktok.db.session import session_scope

    async with session_scope() as db:
        obligation = await db.get(Obligation, reminder_id)
        if obligation is not None:
            obligation.deadline_at = moment
            # Only if something is scheduled. A held reminder has nothing
            # planned, and giving it one here would be the test arranging
            # the very thing it is checking does not happen.
            if obligation.next_reminder_at is not None:
                obligation.next_reminder_at = moment
            return
        await db.execute(update(Reminder).where(Reminder.id == reminder_id).values(due_at=moment))


async def minutes_ago(reminder_id: str, minutes: int = 1) -> None:
    await set_the_moment_to(reminder_id, dt.datetime.now(dt.UTC) - dt.timedelta(minutes=minutes))


async def fire_whatever_is_due(worker_ctx: dict[str, object]) -> int:
    """Run both sweeps and report how many reminders spoke.

    Both, because during the transition a reminder is in either table and a
    test should not have to know which. The obligation sweep counts a
    `time` trigger firing as `triggered`, which is the same event the
    reminder sweep calls a batch of one.
    """
    from toktok_worker.tasks.obligations import sweep_obligations
    from toktok_worker.tasks.reminders import sweep_due_reminders

    legacy = await sweep_due_reminders(worker_ctx)
    theirs = await sweep_obligations(worker_ctx)
    return int(legacy["batch"]) + int(theirs.get("triggered", 0))


async def make_reminder(
    http: AsyncClient,
    session: dict[str, Any],
    *,
    title: str = "Call Abhilash",
    in_minutes: int = 60,
    **extra: Any,
) -> dict[str, Any]:
    due = dt.datetime.now(dt.UTC) + dt.timedelta(minutes=in_minutes)
    response = await http.post(
        "/v1/reminders",
        json={"title": title, "due_at": due.isoformat(), **extra},
        headers=auth_headers(session),
    )
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


class TestUnderstanding:
    async def test_parsing_creates_nothing(self, client: AsyncClient) -> None:
        """The load-bearing property of /parse.

        A reminder must not exist until the user has seen the English title
        and the resolved time and agreed to them.
        """
        session = await register(client)
        preview = await client.post(
            "/v1/reminders/parse",
            json={
                "text": "Remind me tomorrow at 10 AM to call Abhilash",
                "timezone": "Asia/Kolkata",
            },
            headers=auth_headers(session),
        )
        assert preview.status_code == 200, preview.text
        assert preview.json()["title"] == "Call Abhilash"

        listing = await client.get("/v1/reminders", headers=auth_headers(session))
        assert listing.json()["reminders"] == []

    async def test_the_preview_carries_a_label_the_card_can_show(self, client: AsyncClient) -> None:
        session = await register(client)
        preview = await client.post(
            "/v1/reminders/parse",
            json={
                "text": "Remind me tomorrow at 10 AM to call Abhilash",
                "timezone": "Asia/Kolkata",
            },
            headers=auth_headers(session),
        )
        body = preview.json()
        # Rendered server-side so web and Android cannot disagree about which
        # day a late-evening reminder falls on.
        assert body["due_label"] == "Tomorrow · 10:00 AM"
        assert body["needs_clarification"] is False

    async def test_a_request_with_no_time_is_a_task_rather_than_a_question(
        self, client: AsyncClient
    ) -> None:
        """The parse says which kind of thing was asked for.

        `create_task` is not a `create` with a null time, because the two go
        to different endpoints: a reminder is built around a moment and
        `ReminderOut.due_at` is not nullable, so a timeless row cannot be one.
        The client posts a task to `/v1/obligations`, where open tasks
        already live and already start asking by themselves.
        """
        session = await register(client)
        preview = await client.post(
            "/v1/reminders/parse",
            json={"text": "Remind me to call the bank"},
            headers=auth_headers(session),
        )

        body = preview.json()
        assert body["action"] == "create_task"
        assert body["needs_clarification"] is False
        assert body["due_at"] is None
        assert body["title"] == "Call the bank"

    async def test_a_spoken_request_is_stored_in_english_only(self, client: AsyncClient) -> None:
        """Voice reuses /v1/ai/transcribe, which returns English by contract.

        What arrives here is that English. `language` records what was
        *spoken* for the audit trail; there is no field on a reminder that
        could hold the Telugu words, so none can leak to a client.
        """
        session = await register(client)
        created = await make_reminder(
            client,
            session,
            title="Call Abhilash",
            source="voice",
            source_transcript="Remind me tomorrow at 7 PM to call Abhilash",
            language="te-IN",
        )
        assert created["title"] == "Call Abhilash"
        assert created["language"] == "te-IN"
        assert created["source"] == "voice"
        assert "source_transcript" not in created


class TestOwnership:
    async def test_another_users_reminder_is_invisible(self, client: AsyncClient) -> None:
        owner = await register(client, email="owner@example.com", display_name="Owner")
        intruder = await register(client, email="other@example.com", display_name="Other")
        reminder = await make_reminder(client, owner)

        response = await client.get(
            f"/v1/reminders/{reminder['id']}", headers=auth_headers(intruder)
        )
        # Not 403: confirming that a reminder with this id exists is itself a
        # leak, so it answers exactly as it would for an id that never was.
        assert response.status_code == 404

    async def test_another_users_reminder_cannot_be_changed(self, client: AsyncClient) -> None:
        owner = await register(client, email="owner@example.com", display_name="Owner")
        intruder = await register(client, email="other@example.com", display_name="Other")
        reminder = await make_reminder(client, owner)

        for method, path, payload in (
            ("patch", "", {"title": "Hijacked"}),
            ("post", "/snooze", {"minutes": 30}),
            ("post", "/complete", None),
            ("delete", "", None),
        ):
            call = getattr(client, method)
            kwargs: dict[str, Any] = {"headers": auth_headers(intruder)}
            if payload is not None:
                kwargs["json"] = payload
            response = await call(f"/v1/reminders/{reminder['id']}{path}", **kwargs)
            assert response.status_code == 404, f"{method} {path} leaked"

        # And the original is untouched.
        still = await client.get(f"/v1/reminders/{reminder['id']}", headers=auth_headers(owner))
        assert still.json()["title"] == "Call Abhilash"
        assert still.json()["status"] == "pending"

    async def test_a_listing_only_holds_your_own(self, client: AsyncClient) -> None:
        owner = await register(client, email="owner@example.com", display_name="Owner")
        other = await register(client, email="other@example.com", display_name="Other")
        await make_reminder(client, owner, title="Mine")
        await make_reminder(client, other, title="Theirs")

        listing = await client.get("/v1/reminders", headers=auth_headers(owner))
        titles = [r["title"] for r in listing.json()["reminders"]]
        assert titles == ["Mine"]


class TestAmbiguityIsRefused:
    async def test_two_matching_reminders_change_nothing(self, client: AsyncClient) -> None:
        """The brief's hardest rule: never silently change one of several."""
        session = await register(client)
        await make_reminder(client, session, title="Pay the electricity bill", in_minutes=60)
        await make_reminder(client, session, title="Electricity bill meter reading", in_minutes=120)

        preview = await client.post(
            "/v1/reminders/parse",
            json={"text": "Cancel my electricity bill reminder"},
            headers=auth_headers(session),
        )
        body = preview.json()
        assert body["action"] == "cancel"
        assert body["ambiguous"] is True
        assert len(body["matches"]) == 2

        # Nothing was cancelled: both are still live and the user chooses.
        listing = await client.get("/v1/reminders", headers=auth_headers(session))
        assert all(r["status"] == "pending" for r in listing.json()["reminders"])

    async def test_one_match_is_offered_without_being_applied(self, client: AsyncClient) -> None:
        session = await register(client)
        await make_reminder(client, session, title="Pay the electricity bill")

        preview = await client.post(
            "/v1/reminders/parse",
            json={"text": "Cancel my electricity bill reminder"},
            headers=auth_headers(session),
        )
        body = preview.json()
        assert body["ambiguous"] is False
        assert len(body["matches"]) == 1
        # Still not applied — /parse never writes, however certain it is.
        listing = await client.get("/v1/reminders", headers=auth_headers(session))
        assert listing.json()["reminders"][0]["status"] == "pending"

    async def test_matching_never_reaches_another_users_reminders(
        self, client: AsyncClient
    ) -> None:
        owner = await register(client, email="owner@example.com", display_name="Owner")
        other = await register(client, email="other@example.com", display_name="Other")
        await make_reminder(client, other, title="Pay the electricity bill")

        preview = await client.post(
            "/v1/reminders/parse",
            json={"text": "Cancel my electricity bill reminder"},
            headers=auth_headers(owner),
        )
        assert preview.json()["matches"] == []


class TestManaging:
    async def test_the_full_life_of_a_reminder(self, client: AsyncClient) -> None:
        session = await register(client)
        reminder = await make_reminder(client, session)
        rid = reminder["id"]

        edited = await client.patch(
            f"/v1/reminders/{rid}",
            json={"title": "Call Abhilash about the invoice"},
            headers=auth_headers(session),
        )
        assert edited.json()["title"] == "Call Abhilash about the invoice"

        snoozed = await client.post(
            f"/v1/reminders/{rid}/snooze", json={"minutes": 15}, headers=auth_headers(session)
        )
        assert snoozed.status_code == 200
        assert snoozed.json()["snoozed"] is True

        done = await client.post(f"/v1/reminders/{rid}/complete", headers=auth_headers(session))
        assert done.json()["status"] == "completed"
        assert done.json()["completed_at"] is not None

        gone = await client.delete(f"/v1/reminders/{rid}", headers=auth_headers(session))
        assert gone.status_code == 204

    async def test_today_and_upcoming_are_split_server_side(self, client: AsyncClient) -> None:
        session = await register(client)
        await make_reminder(client, session, title="Soon", in_minutes=5)
        await make_reminder(client, session, title="Next week", in_minutes=60 * 24 * 7)

        # Asked for in a zone where it is the middle of the afternoon, so that
        # "five minutes from now" is unambiguously still today. With a fixed
        # zone this failed in the ten minutes before midnight there — an hour
        # a suite run does eventually hit, and when it did it looked exactly
        # like a regression. See `a_zone_where_it_is_midday`.
        listing = await client.get(
            "/v1/reminders",
            params={"timezone": a_zone_where_it_is_midday()},
            headers=auth_headers(session),
        )
        body = listing.json()
        assert [r["title"] for r in body["today"]] == ["Soon"]
        assert [r["title"] for r in body["upcoming"]] == ["Next week"]

    async def test_late_at_night_an_hour_from_now_is_tomorrow(self, client: AsyncClient) -> None:
        """The split follows the caller's day, not the server's.

        The same reminder, the same instant, asked for from two places: at
        midday "in two hours" is today, and at eleven at night it is not.
        Nothing about the row changes — only who is asking.

        This is the test whose absence let a flake live here. The split was
        only ever checked from one hard-coded zone at whatever time the suite
        happened to run, so "the bucketing depends on the timezone parameter"
        was assumed rather than asserted, and the dependency only showed
        itself as a failure near midnight.
        """
        session = await register(client)
        await make_reminder(client, session, title="Soon", in_minutes=120)

        async def buckets(zone: str) -> tuple[list[str], list[str]]:
            # `params=`, not an f-string. See `a_zone_where_the_local_hour_is`:
            # a zone name with a `+` in it decodes to a space in a query
            # string, so the server cannot resolve it and falls back to the
            # account's own zone — which looks exactly like the bucketing
            # being wrong, and only for the eleven hours of the day when the
            # computed offset comes out positive.
            listing = await client.get(
                "/v1/reminders", params={"timezone": zone}, headers=auth_headers(session)
            )
            body = listing.json()
            return (
                [r["title"] for r in body["today"]],
                [r["title"] for r in body["upcoming"]],
            )

        assert await buckets(a_zone_where_it_is_midday()) == (["Soon"], [])
        # Eleven at night there, so two hours from now is past midnight.
        assert await buckets(a_zone_where_the_local_hour_is(23)) == ([], ["Soon"])

    async def test_something_from_a_previous_day_is_not_called_today(
        self, client: AsyncClient, worker_ctx: dict[str, object]
    ) -> None:
        """A one-off stays pending after it fires, on purpose, so it can still
        be snoozed or completed. That is only safe because "today" has a lower
        bound — without one, a reminder that rang last week sits in Today for
        ever, and Today stops meaning anything.
        """
        session = await register(client)
        stale = await make_reminder(client, session, title="Rang last week", in_minutes=1)
        todays = await make_reminder(client, session, title="Due later today", in_minutes=30)

        # Both pinned to instants rather than left as offsets from `now`.
        #
        # "in 30 minutes" is *tomorrow* when the suite runs at 23:45, which is
        # how this test failed for the last half hour of every day — the bucket
        # was right and the fixture was wrong. Midday in the queried zone is
        # inside today whatever the clock says, and `today` is a calendar-date
        # bucket rather than a future-only one (see `_bucket` in the service),
        # so where inside the day it sits does not matter to what is asserted.
        zone = ZoneInfo("Asia/Kolkata")
        local_today = dt.datetime.now(dt.UTC).astimezone(zone).date()
        midday = dt.datetime.combine(local_today, dt.time(12, 0), tzinfo=zone)

        await minutes_ago(stale["id"], minutes=60 * 24 * 7)
        await set_the_moment_to(todays["id"], midday.astimezone(dt.UTC))
        await fire_whatever_is_due(worker_ctx)

        listing = await client.get(
            "/v1/reminders?timezone=Asia/Kolkata", headers=auth_headers(session)
        )
        body = listing.json()

        assert [r["title"] for r in body["overdue"]] == ["Rang last week"]
        assert [r["title"] for r in body["today"]] == ["Due later today"]

    async def test_an_overdue_reminder_is_still_live_and_actionable(
        self, client: AsyncClient
    ) -> None:
        """Moved out of Today, not hidden and not quietly completed — the
        server cannot claim somebody dealt with it."""
        session = await register(client)
        stale = await make_reminder(client, session, title="Still mine to do", in_minutes=1)
        await minutes_ago(stale["id"], minutes=60 * 24 * 3)

        listing = await client.get(
            "/v1/reminders?timezone=Asia/Kolkata", headers=auth_headers(session)
        )
        assert [r["title"] for r in listing.json()["reminders"]] == ["Still mine to do"]
        assert listing.json()["overdue"][0]["status"] == "pending"

        done = await client.post(
            f"/v1/reminders/{stale['id']}/complete", headers=auth_headers(session)
        )
        assert done.status_code == 200
        assert done.json()["status"] == "completed"

    async def test_earlier_today_is_still_today(self, client: AsyncClient) -> None:
        """The boundary is the start of the local day, not `now`. Something
        due at 9 AM and read at 11 AM has not moved to another day."""
        from toktok.core import reminders as rules

        session = await register(client)
        created = await make_reminder(client, session, title="This morning", in_minutes=1)

        # The first minute of the local day: already past at any hour this
        # runs, and unambiguously today at every one of them. An offset from
        # `now` instead would fall off the start of the day around midnight,
        # and a test that skips itself for two hours a night is a test that
        # can hide a regression for two hours a night.
        zone = rules.resolve_zone("Asia/Kolkata")
        local_now = dt.datetime.now(dt.UTC).astimezone(zone)
        earlier = local_now.replace(hour=0, minute=1, second=0, microsecond=0)

        await set_the_moment_to(created["id"], earlier.astimezone(dt.UTC))

        listing = await client.get(
            "/v1/reminders?timezone=Asia/Kolkata", headers=auth_headers(session)
        )
        body = listing.json()
        assert [r["title"] for r in body["today"]] == ["This morning"]
        assert body["overdue"] == []

    async def test_a_reminder_is_personal_unless_it_says_otherwise(
        self, client: AsyncClient
    ) -> None:
        """Everything creating reminders today is somebody reminding
        themselves, so that is the default rather than a required field."""
        session = await register(client)
        created = await make_reminder(client, session, title="Pay the bill", in_minutes=30)

        assert created["type"] == "personal"

    async def test_a_type_is_kept_and_returned(self, client: AsyncClient) -> None:
        session = await register(client)
        due = dt.datetime.now(dt.UTC) + dt.timedelta(hours=2)
        created = await client.post(
            "/v1/reminders",
            json={
                "title": "Confirm the login logic is done",
                "due_at": due.isoformat(),
                "type": "follow_up",
            },
            headers=auth_headers(session),
        )
        assert created.status_code == 201
        assert created.json()["type"] == "follow_up"

        fetched = await client.get(
            f"/v1/reminders/{created.json()['id']}", headers=auth_headers(session)
        )
        assert fetched.json()["type"] == "follow_up"

    async def test_an_unknown_type_is_refused(self, client: AsyncClient) -> None:
        """The eight are a closed set. A typo that silently became a ninth
        would be invisible until something tried to act on it."""
        session = await register(client)
        due = dt.datetime.now(dt.UTC) + dt.timedelta(hours=2)
        response = await client.post(
            "/v1/reminders",
            json={"title": "Nope", "due_at": due.isoformat(), "type": "urgent"},
            headers=auth_headers(session),
        )
        assert response.status_code == 422

    async def test_a_reminder_in_the_past_is_refused(self, client: AsyncClient) -> None:
        session = await register(client)
        past = dt.datetime.now(dt.UTC) - dt.timedelta(hours=1)
        response = await client.post(
            "/v1/reminders",
            json={"title": "Too late", "due_at": past.isoformat()},
            headers=auth_headers(session),
        )
        assert response.status_code == 422

    async def test_snoozing_counts_from_now_not_from_the_original_time(
        self, client: AsyncClient
    ) -> None:
        """Snoozing something that fired an hour ago by ten minutes has to
        mean ten minutes from now, or it fires again immediately."""
        session = await register(client)
        reminder = await make_reminder(client, session, in_minutes=1)
        before = dt.datetime.now(dt.UTC)

        snoozed = await client.post(
            f"/v1/reminders/{reminder['id']}/snooze",
            json={"minutes": 30},
            headers=auth_headers(session),
        )
        due = dt.datetime.fromisoformat(snoozed.json()["due_at"])
        assert due > before + dt.timedelta(minutes=29)


class TestRecurring:
    async def test_completing_one_instance_keeps_the_series(self, client: AsyncClient) -> None:
        """The most common way a recurring reminder disappears by accident."""
        session = await register(client)
        due = dt.datetime.now(dt.UTC) + dt.timedelta(minutes=30)
        created = await client.post(
            "/v1/reminders",
            json={
                "title": "Team meeting",
                "due_at": due.isoformat(),
                "timezone": "Asia/Kolkata",
                "recurrence": {"freq": "weekly", "by_weekday": [0], "hour": 9, "minute": 0},
            },
            headers=auth_headers(session),
        )
        assert created.status_code == 201, created.text
        reminder = created.json()
        assert reminder["recurrence"]["label"] == "Every Monday at 9:00 AM"
        first_due = dt.datetime.fromisoformat(reminder["due_at"])

        done = await client.post(
            f"/v1/reminders/{reminder['id']}/complete", headers=auth_headers(session)
        )
        body = done.json()
        # Still pending, and moved on to the next Monday rather than ending.
        assert body["status"] == "pending"
        assert dt.datetime.fromisoformat(body["due_at"]) > first_due

    async def test_pausing_and_resuming(self, client: AsyncClient) -> None:
        session = await register(client)
        due = dt.datetime.now(dt.UTC) + dt.timedelta(minutes=30)
        created = await client.post(
            "/v1/reminders",
            json={
                "title": "Standup",
                "due_at": due.isoformat(),
                "recurrence": {"freq": "daily", "hour": 9},
            },
            headers=auth_headers(session),
        )
        rid = created.json()["id"]

        paused = await client.post(f"/v1/reminders/{rid}/pause", headers=auth_headers(session))
        assert paused.json()["status"] == "paused"

        resumed = await client.post(f"/v1/reminders/{rid}/resume", headers=auth_headers(session))
        assert resumed.json()["status"] == "pending"
        # And it caught up rather than firing for every day it was held.
        assert dt.datetime.fromisoformat(resumed.json()["due_at"]) > dt.datetime.now(dt.UTC)

    async def test_a_one_off_cannot_be_paused(self, client: AsyncClient) -> None:
        session = await register(client)
        reminder = await make_reminder(client, session)
        response = await client.post(
            f"/v1/reminders/{reminder['id']}/pause", headers=auth_headers(session)
        )
        assert response.status_code == 422


class TestFiring:
    async def test_the_sweep_fires_what_is_due_and_nothing_else(
        self, client: AsyncClient, worker_ctx: dict[str, object]
    ) -> None:
        session = await register(client)
        await make_reminder(client, session, title="Later", in_minutes=600)
        ready = await make_reminder(client, session, title="Now", in_minutes=1)

        # Drag it into the past the way the passage of time would.
        await minutes_ago(ready["id"])

        assert await fire_whatever_is_due(worker_ctx) == 1

        after = await client.get(f"/v1/reminders/{ready['id']}", headers=auth_headers(session))
        assert after.json()["fire_count"] == 1

    async def test_a_fired_one_off_does_not_fire_again(
        self, client: AsyncClient, worker_ctx: dict[str, object]
    ) -> None:
        """It stays `pending` so the user can still act on it, which is
        exactly why a second sweep must not pick it up."""
        session = await register(client)
        ready = await make_reminder(client, session, title="Once", in_minutes=1)
        await minutes_ago(ready["id"])

        assert await fire_whatever_is_due(worker_ctx) == 1
        # The second pass finds it being chased rather than due to fire. It
        # is still `pending` to a client, which is the point of the
        # assertions below — what must not happen is a second *firing*.
        assert await fire_whatever_is_due(worker_ctx) == 0

        after = await client.get(f"/v1/reminders/{ready['id']}", headers=auth_headers(session))
        assert after.json()["fire_count"] == 1
        assert after.json()["status"] == "pending"

    async def test_a_recurring_reminder_advances_instead_of_repeating(
        self, client: AsyncClient, worker_ctx: dict[str, object]
    ) -> None:
        session = await register(client)
        due = dt.datetime.now(dt.UTC) + dt.timedelta(minutes=30)
        created = await client.post(
            "/v1/reminders",
            json={
                "title": "Tablets",
                "due_at": due.isoformat(),
                "recurrence": {"freq": "daily", "hour": 9},
            },
            headers=auth_headers(session),
        )
        rid = created.json()["id"]
        await minutes_ago(rid)

        assert await fire_whatever_is_due(worker_ctx) == 1
        after = await client.get(f"/v1/reminders/{rid}", headers=auth_headers(session))
        body = after.json()
        assert body["fire_count"] == 1
        assert body["status"] == "pending"

        # And a second sweep does not fire it again.
        assert await fire_whatever_is_due(worker_ctx) == 0

    async def test_a_paused_reminder_does_not_fire(
        self, client: AsyncClient, worker_ctx: dict[str, object]
    ) -> None:
        session = await register(client)
        due = dt.datetime.now(dt.UTC) + dt.timedelta(minutes=30)
        created = await client.post(
            "/v1/reminders",
            json={
                "title": "Held",
                "due_at": due.isoformat(),
                "recurrence": {"freq": "daily", "hour": 9},
            },
            headers=auth_headers(session),
        )
        rid = created.json()["id"]
        await client.post(f"/v1/reminders/{rid}/pause", headers=auth_headers(session))
        await minutes_ago(rid)

        assert await fire_whatever_is_due(worker_ctx) == 0

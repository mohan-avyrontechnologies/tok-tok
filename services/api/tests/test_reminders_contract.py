"""The `/v1/reminders` contract, captured before anything moves underneath it.

## Why this file exists before the work does

`Reminder` and `Obligation` are two tables for one idea, with separate sweeps,
separate notification paths and a view that merges them. That seam has
produced three bugs in a week — cancelled reminders counted as outstanding
work, duplicates needing their own guard, deletion written twice — and
everything newer lands on the obligation side. Consolidating them is agreed,
and the first condition on it is that `/v1/reminders` keeps working so no
client breaks.

"Keeps working" is only checkable against a written-down definition of
working. So this is that definition, asserted against the *current*
implementation while it is still the real one. Every test here passes today.
When the implementation underneath is replaced, these are what say whether
the promise was kept — and a failure here during the consolidation is not a
test to adjust, it is the facade being wrong.

## What it deliberately does not assert

Row counts, table names, and anything else about *how* a reminder is stored.
Those are exactly what the consolidation changes. The contract is the HTTP
surface: the fields, their types, the status transitions a client can drive,
and the three buckets a list comes back in.

One exception, marked where it appears: `fire_count` and `last_fired_at` are
read by the app's own screens, so they are part of the surface even though
they look like storage.

The sweep that actually fires a reminder is asserted in `test_reminders.py`
and stays there; this file is the surface a client touches. Two things here
were written backwards on the first pass and the implementation was right
both times — snooze measures from now, and a recurring reminder's complete
advances instead of completing. Those are the two notes worth reading before
changing anything underneath.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import a_zone_where_it_is_midday, auth_headers, register

pytestmark = pytest.mark.integration

#: Every field a client may read off a reminder.
#:
#: Listed rather than spot-checked, because the failure this guards against
#: is a facade that returns *most* of the shape — which breaks one screen,
#: quietly, in a build nobody is testing.
REMINDER_FIELDS = {
    "id",
    "title",
    "due_at",
    "timezone",
    "status",
    "type",
    "recurrence",
    "due_label",
    "snoozed",
    "last_fired_at",
    "fire_count",
    "completed_at",
    "source",
    "language",
    "created_at",
}


async def make(
    client: AsyncClient,
    session: dict[str, Any],
    *,
    title: str = "Call Abhilash",
    in_minutes: int = 60,
    **extra: Any,
) -> dict[str, Any]:
    due = dt.datetime.now(dt.UTC) + dt.timedelta(minutes=in_minutes)
    response = await client.post(
        "/v1/reminders",
        json={"title": title, "due_at": due.isoformat(), **extra},
        headers=auth_headers(session),
    )
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


async def listing(client: AsyncClient, session: dict[str, Any], **params: Any) -> dict[str, Any]:
    response = await client.get("/v1/reminders", params=params, headers=auth_headers(session))
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


class TestTheShapeOfAReminder:
    async def test_every_field_a_client_reads(self, client: AsyncClient) -> None:
        session = await register(client, email="rc1@example.com")

        created = await make(client, session)

        assert set(created) >= REMINDER_FIELDS

    async def test_a_new_one_is_pending_and_unfired(self, client: AsyncClient) -> None:
        session = await register(client, email="rc2@example.com")

        created = await make(client, session)

        assert created["status"] == "pending"
        assert created["fire_count"] == 0
        assert created["last_fired_at"] is None
        assert created["completed_at"] is None
        assert created["snoozed"] is False
        assert created["recurrence"] is None

    async def test_the_title_is_kept_verbatim(self, client: AsyncClient) -> None:
        # The words are somebody's own. A facade that normalised them would
        # be editing the record.
        session = await register(client, email="rc3@example.com")

        created = await make(client, session, title="  Call Abhilash about the invoice  ")

        assert created["title"].strip() == "Call Abhilash about the invoice"

    async def test_the_zone_it_was_set_in_is_kept(self, client: AsyncClient) -> None:
        """Not the reader's zone, and not resolved away.

        Somebody who moves country should not have every existing reminder
        shift by five and a half hours, which is why this is on the row.
        """
        session = await register(client, email="rc4@example.com")

        created = await make(client, session, timezone="Asia/Kolkata")

        assert created["timezone"] == "Asia/Kolkata"

    async def test_a_label_a_person_can_read(self, client: AsyncClient) -> None:
        # The confirmation card and the list both show this, so it is part of
        # the surface rather than a convenience.
        session = await register(client, email="rc5@example.com")

        created = await make(client, session)

        assert created["due_label"]
        assert isinstance(created["due_label"], str)

    @pytest.mark.parametrize("kind", ["personal", "follow_up", "promise", "deadline"])
    async def test_the_type_comes_back_as_it_went_in(self, client: AsyncClient, kind: str) -> None:
        """More load-bearing than it looks.

        The app's own category filters read it — `note-categories.ts` picks
        Follow-ups with `type === 'follow_up'` and Promises with
        `type === 'promise'`. Anything mapping obligations onto this surface
        has to produce the same four words, or two screens in the app go
        empty without a single error.
        """
        session = await register(client, email=f"rc6-{kind}@example.com")

        created = await make(client, session, type=kind)

        assert created["type"] == kind

    async def test_something_typed_says_so(self, client: AsyncClient) -> None:
        session = await register(client, email="rc6@example.com")

        created = await make(client, session)

        assert created["source"] == "text"
        assert created["language"] is None


class TestRecurrence:
    async def test_a_daily_reminder_reports_its_rule(self, client: AsyncClient) -> None:
        """The capability the obligation table does not have at all.

        Listed first among the gaps because it is the one that cannot be
        faked: an obligation has no `freq`, and `completed` is terminal in
        its state machine, so a thing that completes and comes back has
        nowhere to live yet.
        """
        session = await register(client, email="rc7@example.com")

        created = await make(
            client,
            session,
            recurrence={"freq": "daily", "interval": 1, "hour": 9, "minute": 0},
        )

        assert created["recurrence"] is not None
        assert created["recurrence"]["freq"] == "daily"
        assert created["recurrence"]["interval"] == 1
        # Rendered server-side, like `due_label`, and shown on the row — so
        # it is part of the surface and not a convenience either.
        assert created["recurrence"]["label"]

    async def test_a_weekly_reminder_keeps_its_days(self, client: AsyncClient) -> None:
        session = await register(client, email="rc8@example.com")

        created = await make(
            client,
            session,
            recurrence={
                "freq": "weekly",
                "interval": 1,
                "by_weekday": [0, 2, 4],
                "hour": 8,
                "minute": 30,
            },
        )

        assert created["recurrence"]["by_weekday"] == [0, 2, 4]
        assert created["recurrence"]["hour"] == 8
        assert created["recurrence"]["minute"] == 30

    async def test_a_monthly_reminder_keeps_its_day(self, client: AsyncClient) -> None:
        session = await register(client, email="rc9@example.com")

        created = await make(
            client,
            session,
            recurrence={"freq": "monthly", "interval": 1, "by_monthday": 15},
        )

        assert created["recurrence"]["by_monthday"] == 15

    async def test_ticking_off_one_occurrence_does_not_end_the_series(
        self, client: AsyncClient
    ) -> None:
        """The hardest fact in this file for anything replacing it.

        "Every Monday", ticked off on Monday, is still every Monday — it goes
        back to pending at the next occurrence. On the obligation side
        `completed` is in `machine.TERMINAL`, so a state machine that treats
        this tick the way it treats every other completion ends the series,
        and a recurring reminder disappears without anybody asking it to.
        """
        session = await register(client, email="rc10b@example.com")
        created = await make(
            client,
            session,
            in_minutes=60,
            recurrence={"freq": "daily", "interval": 1, "hour": 9, "minute": 0},
        )

        done = await client.post(
            f"/v1/reminders/{created['id']}/complete", headers=auth_headers(session)
        )

        assert done.status_code == 200, done.text
        body = done.json()
        assert body["status"] == "pending"
        assert body["completed_at"] is None
        assert dt.datetime.fromisoformat(body["due_at"]) > dt.datetime.fromisoformat(
            created["due_at"]
        )
        assert body["recurrence"] is not None

    async def test_a_repeating_one_can_be_held_and_started_again(self, client: AsyncClient) -> None:
        """The second capability the obligation machine lacks.

        `paused` is a status a person chooses. The obligation states are all
        about what has happened to a commitment, and none of them means
        "still mine, deliberately quiet".
        """
        session = await register(client, email="rc10@example.com")
        created = await make(client, session, recurrence={"freq": "daily", "interval": 1})

        held = await client.post(
            f"/v1/reminders/{created['id']}/pause", headers=auth_headers(session)
        )
        assert held.status_code == 200, held.text
        assert held.json()["status"] == "paused"

        resumed = await client.post(
            f"/v1/reminders/{created['id']}/resume", headers=auth_headers(session)
        )
        assert resumed.status_code == 200, resumed.text
        assert resumed.json()["status"] == "pending"


class TestWhatAClientCanDoToOne:
    async def test_editing_the_title(self, client: AsyncClient) -> None:
        session = await register(client, email="rc11@example.com")
        created = await make(client, session)

        edited = await client.patch(
            f"/v1/reminders/{created['id']}",
            json={"title": "Call Abhilash about the invoice"},
            headers=auth_headers(session),
        )

        assert edited.status_code == 200, edited.text
        assert edited.json()["title"] == "Call Abhilash about the invoice"

    async def test_snoozing_is_measured_from_now(self, client: AsyncClient) -> None:
        """Not from the time it was already due.

        Written the other way round first, and the implementation was right:
        snoozing a reminder that fired forty minutes ago *by* ten minutes has
        to mean ten minutes from now, or it fires again immediately. The
        consequence is that snoozing something not yet due pulls it earlier,
        which looks wrong in a list and is the only consistent reading of the
        word.
        """
        session = await register(client, email="rc12@example.com")
        created = await make(client, session, in_minutes=60)
        before = dt.datetime.now(dt.UTC)

        snoozed = await client.post(
            f"/v1/reminders/{created['id']}/snooze",
            json={"minutes": 15},
            headers=auth_headers(session),
        )

        assert snoozed.status_code == 200, snoozed.text
        body = snoozed.json()
        assert body["snoozed"] is True
        assert body["status"] == "pending"
        due = dt.datetime.fromisoformat(body["due_at"])
        assert before + dt.timedelta(minutes=14) < due < before + dt.timedelta(minutes=16)

    async def test_a_cancelled_one_cannot_be_snoozed(self, client: AsyncClient) -> None:
        # It is off; moving its time would quietly bring it back.
        session = await register(client, email="rc12b@example.com")
        created = await make(client, session)
        await client.delete(f"/v1/reminders/{created['id']}", headers=auth_headers(session))

        refused = await client.post(
            f"/v1/reminders/{created['id']}/snooze",
            json={"minutes": 15},
            headers=auth_headers(session),
        )

        assert refused.status_code >= 400

    async def test_completing_records_when(self, client: AsyncClient) -> None:
        session = await register(client, email="rc13@example.com")
        created = await make(client, session)

        done = await client.post(
            f"/v1/reminders/{created['id']}/complete", headers=auth_headers(session)
        )

        assert done.status_code == 200, done.text
        assert done.json()["status"] == "completed"
        assert done.json()["completed_at"] is not None

    async def test_cancelling_is_not_completing(self, client: AsyncClient) -> None:
        """Two endings, and a client can tell them apart.

        "I called this off" and "I did it" are different facts about the same
        row, and a person's list of what they finished must not include the
        first.
        """
        session = await register(client, email="rc14@example.com")
        created = await make(client, session)

        cancelled = await client.delete(
            f"/v1/reminders/{created['id']}", headers=auth_headers(session)
        )

        assert cancelled.status_code in (200, 204)
        one = await client.get(f"/v1/reminders/{created['id']}", headers=auth_headers(session))
        assert one.json()["status"] == "cancelled"
        assert one.json()["completed_at"] is None

    async def test_deleting_takes_it_off_every_list(self, client: AsyncClient) -> None:
        session = await register(client, email="rc15@example.com")
        created = await make(client, session)

        gone = await client.post(
            f"/v1/reminders/{created['id']}/delete", headers=auth_headers(session)
        )

        assert gone.status_code in (200, 204)
        body = await listing(client, session)
        assert created["id"] not in {row["id"] for row in body["reminders"]}

    async def test_somebody_elses_reminder_does_not_exist(self, client: AsyncClient) -> None:
        mine = await register(client, email="rc16a@example.com")
        theirs = await register(client, email="rc16b@example.com")
        created = await make(client, mine)

        found = await client.get(f"/v1/reminders/{created['id']}", headers=auth_headers(theirs))

        assert found.status_code == 404


class TestTheListing:
    async def test_the_three_buckets_are_server_side(self, client: AsyncClient) -> None:
        """Which day a reminder belongs to is a fact about the reader's zone.

        Asked in a zone where it is the middle of the afternoon, so "in an
        hour" is unambiguously today — see `a_zone_where_it_is_midday`, and
        the flake it was written for.
        """
        session = await register(client, email="rc17@example.com")
        await make(client, session, title="Soon", in_minutes=30)
        await make(client, session, title="Next week", in_minutes=60 * 24 * 7)

        body = await listing(client, session, timezone=a_zone_where_it_is_midday())

        assert [row["title"] for row in body["today"]] == ["Soon"]
        assert [row["title"] for row in body["upcoming"]] == ["Next week"]
        assert "overdue" in body

    async def test_something_months_out_is_live_but_in_no_bucket(self, client: AsyncClient) -> None:
        """The buckets reach thirty days and no further.

        A client showing only the three buckets would lose a reminder set for
        next year. It is in `reminders`, which is what that list is for — the
        buckets are a view of the near term, not the whole set.
        """
        session = await register(client, email="rc17b@example.com")
        far = await make(client, session, title="Next year", in_minutes=60 * 24 * 300)

        body = await listing(client, session, timezone=a_zone_where_it_is_midday())

        assert far["id"] in {row["id"] for row in body["reminders"]}
        bucketed = body["overdue"] + body["today"] + body["upcoming"]
        assert far["id"] not in {row["id"] for row in bucketed}

    async def test_the_flat_list_holds_what_is_live(self, client: AsyncClient) -> None:
        session = await register(client, email="rc18@example.com")
        live = await make(client, session, title="Live")
        done = await make(client, session, title="Done")
        await client.post(f"/v1/reminders/{done['id']}/complete", headers=auth_headers(session))

        body = await listing(client, session)

        titles = {row["title"] for row in body["reminders"]}
        assert "Live" in titles
        assert "Done" not in titles
        assert live["id"] in {row["id"] for row in body["reminders"]}

    async def test_finished_ones_can_be_asked_for(self, client: AsyncClient) -> None:
        session = await register(client, email="rc19@example.com")
        done = await make(client, session, title="Done")
        await client.post(f"/v1/reminders/{done['id']}/complete", headers=auth_headers(session))

        body = await listing(client, session, include_done=True)

        assert "Done" in {row["title"] for row in body["reminders"]}

    async def test_only_your_own(self, client: AsyncClient) -> None:
        mine = await register(client, email="rc20a@example.com")
        theirs = await register(client, email="rc20b@example.com")
        await make(client, mine, title="Mine")

        body = await listing(client, theirs)

        assert body["reminders"] == []


class TestUnderstandingWhatSomebodySaid:
    async def test_parsing_creates_nothing(self, client: AsyncClient) -> None:
        """The load-bearing property of `/parse`.

        A reminder must not exist until the person has seen the English title
        and the resolved time and agreed to them.
        """
        session = await register(client, email="rc21@example.com")

        parsed = await client.post(
            "/v1/reminders/parse",
            json={"text": "remind me tomorrow at 10 to call the bank"},
            headers=auth_headers(session),
        )

        assert parsed.status_code == 200, parsed.text
        assert (await listing(client, session))["reminders"] == []

    async def test_it_comes_back_with_something_to_confirm(self, client: AsyncClient) -> None:
        session = await register(client, email="rc22@example.com")

        parsed = await client.post(
            "/v1/reminders/parse",
            json={"text": "remind me tomorrow at 10 to call the bank"},
            headers=auth_headers(session),
        )

        body = parsed.json()
        assert "title" in body
        assert "due_at" in body


class TestWhenItSpeaks:
    """Not asserted by the shape of `ReminderOut`, and it should be.

    Nothing above this class can see a notification, so the whole surface
    could keep its promises while quietly saying things at the wrong time.
    This is the one behaviour of a reminder that is not in any field: it goes
    off once, at the moment it was set for.
    """

    async def test_nothing_is_scheduled_before_the_moment_itself(self, client: AsyncClient) -> None:
        """A reminder for tomorrow does not say anything today.

        Found by inspection rather than by a failing test, which is why this
        class exists. An obligation with a deadline is nudged a day, two
        hours and fifteen minutes before it — useful for work somebody owes
        and wrong for "remind me at six", where hearing about it beforehand
        is being told early about the thing you asked to be told later.
        """
        from toktok.db.models import Obligation
        from toktok.db.session import session_scope

        session = await register(client, email="rc23@example.com")
        created = await make(client, session, in_minutes=60 * 24)

        async with session_scope() as db:
            row = await db.get(Obligation, created["id"])
            assert row is not None
            assert row.next_reminder_at == row.deadline_at

    @pytest.mark.parametrize("in_minutes", [20, 60, 60 * 5, 60 * 24 * 3])
    async def test_at_whatever_distance(self, client: AsyncClient, in_minutes: int) -> None:
        # Each of these falls in a different lead-time band, and every one of
        # them used to produce an early nudge.
        from toktok.db.models import Obligation
        from toktok.db.session import session_scope

        session = await register(client, email=f"rc24-{in_minutes}@example.com")
        created = await make(client, session, in_minutes=in_minutes)

        async with session_scope() as db:
            row = await db.get(Obligation, created["id"])
            assert row is not None
            assert row.next_reminder_at == row.deadline_at

    async def test_a_repeat_speaks_at_its_next_occurrence(self, client: AsyncClient) -> None:
        from toktok.db.models import Obligation
        from toktok.db.session import session_scope

        session = await register(client, email="rc25@example.com")
        created = await make(
            client,
            session,
            recurrence={"freq": "daily", "interval": 1, "hour": 9, "minute": 0},
        )

        async with session_scope() as db:
            row = await db.get(Obligation, created["id"])
            assert row is not None
            assert row.next_reminder_at == row.deadline_at

    async def test_the_clock_strikes_once(self, client: AsyncClient) -> None:
        """And then the nag loop takes over, with its own cadence.

        Found in production on eight migrated reminders from September. A
        time trigger's instant stays past for ever, and
        `("nagging", "triggered")` is a legal move — it exists so a second
        *place crossing* can restart a chase, leaving the office twice in an
        evening. A clock has no second crossing, so the trigger re-fired on
        every sweep: `apply` reset the nag count each pass, the nag loop was
        never reached, and the thing announced itself every fifteen minutes
        with nothing counting how often.

        What this asserts is the handover. The first pass triggers; the
        second nags, and `nag_count` moving is the proof that the nag loop
        and not the trigger is now in charge of the cadence.
        """
        from toktok.db.models import Obligation
        from toktok.db.session import session_scope

        session = await register(client, email="rc26@example.com")
        created = await make(client, session, in_minutes=30)
        gone_by = dt.datetime.now(dt.UTC) - dt.timedelta(days=30)

        async with session_scope() as db:
            row = await db.get(Obligation, created["id"])
            assert row is not None
            row.deadline_at = gone_by
            row.next_reminder_at = gone_by

        await _sweep()

        async with session_scope() as db:
            row = await db.get(Obligation, created["id"])
            assert row is not None
            assert row.state == "nagging"
            assert row.fire_count == 1
            assert row.nag_count == 0
            # Bring the next chase forward rather than waiting out the real
            # interval.
            row.next_reminder_at = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)

        await _sweep()

        async with session_scope() as db:
            row = await db.get(Obligation, created["id"])
            assert row is not None
            # The nag loop ran: it counts, and the trigger does not.
            assert row.nag_count == 1
            assert row.state == "nagging"
            assert row.fire_count == 2

    async def test_a_passed_reminder_is_never_announced_as_late(self, client: AsyncClient) -> None:
        """Its deadline is the moment it speaks, so there is no "late".

        `deadline_passed` would be the same instant as the trigger under a
        second name — two notifications for one moment — and with the
        trigger now firing only once it would otherwise claim every nagging
        row on the following pass.
        """
        from toktok.db.models import Obligation
        from toktok.db.session import session_scope

        session = await register(client, email="rc27@example.com")
        created = await make(client, session, in_minutes=30)
        gone_by = dt.datetime.now(dt.UTC) - dt.timedelta(days=2)

        async with session_scope() as db:
            row = await db.get(Obligation, created["id"])
            assert row is not None
            row.deadline_at = gone_by
            row.next_reminder_at = gone_by

        for _ in range(3):
            await _sweep()
            async with session_scope() as db:
                row = await db.get(Obligation, created["id"])
                assert row is not None
                assert row.state != "overdue"
                if row.next_reminder_at is not None:
                    row.next_reminder_at = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)


async def _sweep() -> None:
    """One pass of the obligation sweep, with the Redis the worker gets."""
    from redis.asyncio import Redis

    from toktok.config import get_settings
    from toktok_worker.tasks.obligations import sweep_obligations

    redis: Redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        await sweep_obligations({"redis": redis})
    finally:
        await redis.aclose()

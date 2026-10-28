"""The four views, the correction endpoint, and who gets to see them.

Phase 2 adds no new way for the engine to be wrong — it adds the screen that
shows what the engine already recorded. So the tests here are mostly about
*placement*: whether a thing lands in the view a person would look for it in,
and whether the two tables behind the screen can be told apart when they
should be and not when they shouldn't.

The two that matter most:

- a self-set reminder appears beside obligations, because a person does not
  care which table a thing came from;
- a reminder the **old assist path** created does not, because the obligation
  engine is already recording that same commitment and showing both would
  show one promise twice under two different names.

That second one is what makes this phase shippable while the old path is
still writing.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import a_zone_where_it_is_midday, auth_headers, open_direct, register, send
from toktok.config import Settings, get_settings
from toktok.core import obligations as machine
from toktok.core.ids import new_id
from toktok.db.models import Obligation, Reminder
from toktok.db.session import session_scope
from toktok.modules.obligations.schemas import STATE_LABELS, label_for
from toktok.modules.obligations.service import ObligationService

# --- no infrastructure needed ---------------------------------------------


class TestWhoSeesTheViews:
    """Per-user, because this replaces the navigation of a screen in use."""

    def test_nobody_by_default(self) -> None:
        assert Settings().obligations_ui_enabled("01JABCDEFGHJKMNPQRSTVWXYZ") is False

    def test_a_named_user_does(self) -> None:
        settings = Settings(obligations_ui_for=["alice", "bob"])
        assert settings.obligations_ui_enabled("alice") is True
        assert settings.obligations_ui_enabled("bob") is True
        assert settings.obligations_ui_enabled("carol") is False

    def test_the_everybody_switch_overrides_the_list(self) -> None:
        settings = Settings(obligations_ui_for_all=True)
        assert settings.obligations_ui_enabled("anybody-at-all") is True

    def test_the_list_is_read_from_a_plain_csv_string(self) -> None:
        """What an `.env` file actually contains.

        `CsvList` exists because pydantic-settings wants JSON for a list
        field, and nobody writes `["a","b"]` in a dotenv by hand.
        """
        settings = Settings(obligations_ui_for="alice, bob")
        assert settings.obligations_ui_for == ["alice", "bob"]


class TestEveryStateHasAWord:
    """A state the client cannot name is a row it cannot render.

    Pinned against the state machine rather than against a hand-written list,
    so adding a twelfth state fails here instead of shipping a screen that
    says `waiting_for_response` to a person.
    """

    def test_no_state_is_missing_a_label(self) -> None:
        assert set(STATE_LABELS) == set(machine.STATES)

    def test_an_unknown_state_still_reads_as_english(self) -> None:
        assert label_for("waiting_for_response") == "Waiting for reply"
        assert label_for("something_new") == "Something new"


# --- against a real database ----------------------------------------------
#
# Marked per class rather than per module: the two above need no Postgres and
# should keep running on a machine with no Docker, which is the whole point of
# the `integration` split.

NOW = dt.datetime(2026, 10, 1, 9, 0, tzinfo=dt.UTC)


async def an_assignment(
    *,
    assigner: str,
    owner: str,
    task: str = "complete this task",
    deadline: dt.datetime | None = None,
    source_id: str | None = None,
) -> str:
    """A asks B for something. Returns the obligation id."""
    async with session_scope() as db:
        created = await ObligationService(db).create(
            kind="assignment",
            owner_id=owner,
            assigner_id=assigner,
            task=task,
            source_kind="message",
            source_id=source_id or new_id(),
            deadline_at=deadline,
            evidence=f"Please {task}",
            confidence=0.92,
            now=NOW,
        )
        assert created is not None
        return created.id


async def a_reminder(
    *,
    user_id: str,
    title: str = "call the bank",
    due_at: dt.datetime | None = None,
    source_message_id: str | None = None,
    status: str = "pending",
    completed_at: dt.datetime | None = None,
) -> str:
    """A reminder row. `source_message_id` is what makes it *not* self-set."""
    async with session_scope() as db:
        reminder = Reminder(
            id=new_id(),
            user_id=user_id,
            title=title,
            due_at=due_at or dt.datetime.now(dt.UTC) + dt.timedelta(hours=1),
            timezone="Asia/Kolkata",
            status=status,
            type="personal",
            source_message_id=source_message_id,
            completed_at=completed_at,
        )
        db.add(reminder)
        await db.flush()
        return reminder.id


async def a_promise(*, owner: str, owed_to: str, task: str = "send the deck") -> str:
    """B promises one person something. Returns the obligation id.

    No assigner, which is what makes this different from `an_assignment`
    above: nobody handed B the work, B said they would do it. That is what a
    promise picked out of a chat looks like, and it is the shape that used to
    leave the other person with nothing.
    """
    async with session_scope() as db:
        created = await ObligationService(db).create(
            kind="promise",
            owner_id=owner,
            assigner_id=None,
            owed_to=[owed_to],
            task=task,
            source_kind="message",
            source_id=new_id(),
            evidence=f"I will {task}",
            confidence=0.92,
            now=NOW,
        )
        assert created is not None
        return created.id


async def views_for(client: AsyncClient, session: dict[str, Any]) -> dict[str, Any]:
    # In a zone where it is the middle of the afternoon, so "due in an hour"
    # is unambiguously still today. Without it, every test here that asserts
    # on the `today` view was wrong for the last hour of the day in the
    # account's own zone — and failed that way during a suite run that
    # crossed midnight, looking exactly like a regression. See
    # `a_zone_where_it_is_midday`.
    response = await client.get(
        "/v1/obligations/views",
        # Through `params=`: half of these zone names contain a `+`, which a
        # query string decodes as a space. See `a_zone_where_the_local_hour_is`.
        params={"timezone": a_zone_where_it_is_midday()},
        headers=auth_headers(session),
    )
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def titles(items: list[dict[str, Any]]) -> list[str]:
    return [item["title"] for item in items]


@pytest.mark.integration
class TestTheFourViews:
    async def test_mine_and_theirs_are_the_two_questions(self, client: AsyncClient) -> None:
        """What do I owe, and what am I owed.

        The second one is the whole reason this exists — a reminder has no
        assigner, so the old model could not answer it at any cost.
        """
        a = await register(client, email="a-v1@example.com", display_name="A")
        b = await register(client, email="b-v1@example.com", display_name="B")
        await an_assignment(assigner=a["user"]["id"], owner=b["user"]["id"], task="the deck")

        owner = await views_for(client, b)
        assert titles(owner["mine"]) == ["the deck"]
        assert owner["theirs"] == []

        assigner = await views_for(client, a)
        assert titles(assigner["theirs"]) == ["the deck"]
        assert assigner["mine"] == []

    async def test_a_promise_made_to_you_is_in_theirs(self, client: AsyncClient) -> None:
        """The case the views query used to miss entirely.

        A promise has no assigner — nobody handed the person the work — so a
        row somebody else was waiting for matched neither `owner_id` nor
        `assigner_id` and was invisible to them. "I'll send the deck by
        Friday" said to one person lived entirely on the promiser's phone:
        not in their list, no reminder before the deadline, no word when it
        passed. They had to remember unaided that somebody had promised them
        something, which is the thing this product exists to replace.
        """
        a = await register(client, email="a-v1p@example.com", display_name="Abhilash")
        b = await register(client, email="b-v1p@example.com", display_name="Bhavana")
        await a_promise(owner=b["user"]["id"], owed_to=a["user"]["id"], task="the deck")

        owed = await views_for(client, a)
        assert titles(owed["theirs"]) == ["the deck"]
        assert owed["mine"] == []
        # And named, which is the other half. `names_for` resolved the owner
        # and the assigner only, so this row came back with nobody in it.
        assert owed["theirs"][0]["other_party_name"] == "Bhavana"

        # Still the promiser's own task, read from their side.
        promiser = await views_for(client, b)
        assert titles(promiser["mine"]) == ["the deck"]
        assert promiser["mine"][0]["other_party_name"] == "Abhilash"

    async def test_each_row_names_the_other_person(self, client: AsyncClient) -> None:
        """Every row shows the other party, so the names come with the list.

        Resolving them client-side would be one request per row, which is what
        makes a list screen feel slow however fast the list query is.
        """
        a = await register(client, email="a-v2@example.com", display_name="Abhilash")
        b = await register(client, email="b-v2@example.com", display_name="Bhavana")
        await an_assignment(assigner=a["user"]["id"], owner=b["user"]["id"])

        owner = await views_for(client, b)
        assert owner["mine"][0]["other_party_name"] == "Abhilash"
        assert owner["mine"][0]["role"] == "mine"

        assigner = await views_for(client, a)
        assert assigner["theirs"][0]["other_party_name"] == "Bhavana"
        assert assigner["theirs"][0]["role"] == "theirs"

    async def test_today_is_only_what_needs_me(self, client: AsyncClient) -> None:
        """The assigner's waiting item is not a task of the assigner's own.

        A is waiting on B. That belongs in Theirs. Putting it in A's Today as
        well would make somebody else's deadline look like work A has to do.
        """
        a = await register(client, email="a-v3@example.com", display_name="A")
        b = await register(client, email="b-v3@example.com", display_name="B")
        await an_assignment(assigner=a["user"]["id"], owner=b["user"]["id"], task="the deck")

        assert titles((await views_for(client, b))["today"]) == ["the deck"]
        assert (await views_for(client, a))["today"] == []

    async def test_an_unanswered_question_reaches_today_with_no_deadline(
        self, client: AsyncClient
    ) -> None:
        """The row the old model had nowhere to put.

        Something nobody has replied to has no due date to sort it by, so a
        view keyed on dates could not show it at all. It still needs an answer
        today.
        """
        a = await register(client, email="a-v4@example.com", display_name="A")
        b = await register(client, email="b-v4@example.com", display_name="B")
        await an_assignment(
            assigner=a["user"]["id"], owner=b["user"]["id"], task="review it", deadline=None
        )

        today = (await views_for(client, b))["today"]
        assert titles(today) == ["review it"]
        assert today[0]["deadline_at"] is None
        assert today[0]["state_label"] == "Waiting for reply"

    async def test_finishing_it_moves_it_to_done(self, client: AsyncClient) -> None:
        a = await register(client, email="a-v5@example.com", display_name="A")
        b = await register(client, email="b-v5@example.com", display_name="B")
        obligation_id = await an_assignment(
            assigner=a["user"]["id"], owner=b["user"]["id"], task="the deck"
        )

        done = await client.post(
            f"/v1/obligations/{obligation_id}/complete", headers=auth_headers(b)
        )
        assert done.status_code == 200, done.text

        after = await views_for(client, b)
        assert titles(after["done"]) == ["the deck"]
        assert after["mine"] == []
        assert after["today"] == []
        assert after["done"][0]["state_label"] == "Done"

    async def test_an_ending_that_stays_visible_is_not_filed_as_done(
        self, client: AsyncClient
    ) -> None:
        """`unacknowledged` is an ending that keeps its place.

        Done means "what happened". Nobody ever replying did not happen, and
        filing it there is how an unanswered request disappears quietly —
        which is the exact failure `reply_watches` was built to avoid.
        """
        a = await register(client, email="a-v6@example.com", display_name="A")
        b = await register(client, email="b-v6@example.com", display_name="B")
        obligation_id = await an_assignment(assigner=a["user"]["id"], owner=b["user"]["id"])

        async with session_scope() as db:
            row = await db.get(Obligation, obligation_id)
            assert row is not None
            row.state = "unacknowledged"

        after = await views_for(client, b)
        assert after["done"] == []
        assert len(after["mine"]) == 1
        assert after["mine"][0]["state_label"] == "No answer"

    async def test_done_does_not_reach_back_for_ever(self, client: AsyncClient) -> None:
        a = await register(client, email="a-v7@example.com", display_name="A")
        b = await register(client, email="b-v7@example.com", display_name="B")
        recent = await an_assignment(
            assigner=a["user"]["id"], owner=b["user"]["id"], task="this month"
        )
        ancient = await an_assignment(
            assigner=a["user"]["id"], owner=b["user"]["id"], task="last spring"
        )

        long_ago = dt.datetime.now(dt.UTC) - dt.timedelta(days=40)
        async with session_scope() as db:
            for obligation_id, closed in ((recent, None), (ancient, long_ago)):
                row = await db.get(Obligation, obligation_id)
                assert row is not None
                row.state = "completed"
                row.completed_at = closed or dt.datetime.now(dt.UTC)
                row.closed_at = row.completed_at

        after = await views_for(client, b)
        assert titles(after["done"]) == ["this month"]
        # And the old one is gone rather than demoted. Falling out of Done
        # used to drop it back into Mine, where it sat for ever as work still
        # owed — the one thing a list of outstanding work must never do.
        assert after["mine"] == []
        assert after["today"] == []
        assert after["theirs"] == []


@pytest.mark.integration
class TestRemindersAndObligationsInOneList:
    async def test_a_reminder_you_set_yourself_sits_beside_them(self, client: AsyncClient) -> None:
        """A person does not care which table a thing came from."""
        a = await register(client, email="a-r1@example.com", display_name="A")
        b = await register(client, email="b-r1@example.com", display_name="B")
        await an_assignment(assigner=a["user"]["id"], owner=b["user"]["id"], task="the deck")
        await a_reminder(user_id=b["user"]["id"], title="call the bank")

        after = await views_for(client, b)
        assert sorted(titles(after["mine"])) == ["call the bank", "the deck"]
        assert sorted(titles(after["today"])) == ["call the bank", "the deck"]

        reminder_row = next(i for i in after["mine"] if i["title"] == "call the bank")
        assert reminder_row["source"] == "reminder"
        assert reminder_row["role"] == "self"
        # No other party, because there isn't one.
        assert reminder_row["other_party_name"] is None

    async def test_one_promise_is_not_shown_twice(self, client: AsyncClient) -> None:
        """The reason this phase is safe while the old path still writes.

        A reminder with a `source_message_id` was created by the old assist
        engine from a message the obligation engine has also read. Both rows
        describe the same promise. Showing both would show it twice, under
        two different names, with two different states.
        """
        a = await register(client, email="a-r2@example.com", display_name="A")
        b = await register(client, email="b-r2@example.com", display_name="B")
        conversation = await open_direct(client, b, a["user"]["id"])
        # A real message, because `source_message_id` is a foreign key — and
        # being a foreign key is what makes this provenance trustworthy
        # enough to filter on.
        sent = await send(client, b, conversation["id"], "I'll send the draft by 5")
        assert sent.status_code == 201, sent.text
        await a_reminder(
            user_id=b["user"]["id"],
            title="send the draft",
            source_message_id=sent.json()["id"],
        )

        after = await views_for(client, b)
        assert after["mine"] == []
        assert after["today"] == []
        assert after["done"] == []

    async def test_a_finished_reminder_lands_in_done(self, client: AsyncClient) -> None:
        b = await register(client, email="b-r3@example.com", display_name="B")
        await a_reminder(
            user_id=b["user"]["id"],
            title="call the bank",
            status="completed",
            completed_at=dt.datetime.now(dt.UTC),
        )

        after = await views_for(client, b)
        assert titles(after["done"]) == ["call the bank"]
        assert after["mine"] == []


@pytest.mark.integration
class TestCorrectingTheModel:
    """PATCH. The model will be wrong, and the repair has to be one tap."""

    async def test_the_task_can_be_rewritten(self, client: AsyncClient) -> None:
        a = await register(client, email="a-p1@example.com", display_name="A")
        b = await register(client, email="b-p1@example.com", display_name="B")
        obligation_id = await an_assignment(
            assigner=a["user"]["id"], owner=b["user"]["id"], task="the dekc"
        )

        response = await client.patch(
            f"/v1/obligations/{obligation_id}",
            json={"task": "the deck"},
            headers=auth_headers(b),
        )
        assert response.status_code == 200, response.text
        assert response.json()["task"] == "the deck"

        # The dedupe key is derived from the task, so it has to move with it
        # or the next reading of the same sentence becomes a second row.
        async with session_scope() as db:
            row = await db.get(Obligation, obligation_id)
            assert row is not None
            assert row.task_key != ""
        assert "updated" in [e["event"] for e in await events_of(client, b, obligation_id)]

    async def test_an_invented_deadline_can_be_removed(self, client: AsyncClient) -> None:
        """Null clears it; omitting the key leaves it alone.

        The distinction is the whole reason the handler uses `exclude_unset`
        rather than treating null as absent.
        """
        a = await register(client, email="a-p2@example.com", display_name="A")
        b = await register(client, email="b-p2@example.com", display_name="B")
        obligation_id = await an_assignment(
            assigner=a["user"]["id"],
            owner=b["user"]["id"],
            deadline=dt.datetime.now(dt.UTC) + dt.timedelta(days=1),
        )

        # Omitted: untouched.
        kept = await client.patch(
            f"/v1/obligations/{obligation_id}",
            json={"task": "still the deck"},
            headers=auth_headers(b),
        )
        assert kept.json()["deadline_at"] is not None

        # Null: gone.
        cleared = await client.patch(
            f"/v1/obligations/{obligation_id}",
            json={"deadline_at": None},
            headers=auth_headers(b),
        )
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["deadline_at"] is None

    async def test_a_finished_obligation_refuses_edits(self, client: AsyncClient) -> None:
        """Correcting is not the same as rewriting history."""
        a = await register(client, email="a-p3@example.com", display_name="A")
        b = await register(client, email="b-p3@example.com", display_name="B")
        obligation_id = await an_assignment(assigner=a["user"]["id"], owner=b["user"]["id"])
        await client.post(f"/v1/obligations/{obligation_id}/complete", headers=auth_headers(b))

        response = await client.patch(
            f"/v1/obligations/{obligation_id}",
            json={"task": "something else"},
            headers=auth_headers(b),
        )
        assert response.status_code == 422, response.text

    async def test_a_stranger_cannot_edit_yours(self, client: AsyncClient) -> None:
        a = await register(client, email="a-p4@example.com", display_name="A")
        b = await register(client, email="b-p4@example.com", display_name="B")
        intruder = await register(client, email="x-p4@example.com", display_name="X")
        obligation_id = await an_assignment(assigner=a["user"]["id"], owner=b["user"]["id"])

        response = await client.patch(
            f"/v1/obligations/{obligation_id}",
            json={"task": "mine now"},
            headers=auth_headers(intruder),
        )
        assert response.status_code == 404

    async def test_an_unknown_field_is_refused(self, client: AsyncClient) -> None:
        a = await register(client, email="a-p5@example.com", display_name="A")
        b = await register(client, email="b-p5@example.com", display_name="B")
        obligation_id = await an_assignment(assigner=a["user"]["id"], owner=b["user"]["id"])

        response = await client.patch(
            f"/v1/obligations/{obligation_id}",
            json={"state": "completed"},
            headers=auth_headers(b),
        )
        assert response.status_code == 422


async def events_of(
    client: AsyncClient, session: dict[str, Any], obligation_id: str
) -> list[dict[str, Any]]:
    response = await client.get(f"/v1/obligations/{obligation_id}", headers=auth_headers(session))
    assert response.status_code == 200, response.text
    return response.json()["events"]  # type: ignore[no-any-return]


@pytest.mark.integration
class TestTheRoutesDoNotCollide:
    async def test_views_is_not_read_as_an_obligation_id(self, client: AsyncClient) -> None:
        """`/obligations/views` against `/obligations/{id}`.

        FastAPI matches in declaration order, so the wrong order here turns
        the views endpoint into a 404 lookup for an obligation called
        "views" — and the mistake is invisible until a client calls it.
        """
        b = await register(client, email="b-order@example.com", display_name="B")
        response = await client.get("/v1/obligations/views", headers=auth_headers(b))

        assert response.status_code == 200
        # Five views now: `suggested` is the confirmation gate, and it is
        # first because it is the one view that asks something of the reader.
        assert set(response.json()) == {"suggested", "today", "mine", "theirs", "done"}

    def test_no_literal_path_is_shadowed_by_a_parameter(self) -> None:
        """The general rule, checked against the routing table itself.

        One test per endpoint is how `/fences` went unnoticed. It was declared
        *below* `GET /{obligation_id}`, so every call to it was a lookup for
        an obligation whose id is the word "fences" — a `404` saying "that no
        longer exists" for a list the phone had asked for correctly. Place
        reminders could not work for two days and the only symptom was
        silence: the phone was told to watch nothing, so it watched nothing.
        A docstring on the endpoint claimed the ordering was right.

        So this walks every route the app has and asks Starlette's own matcher
        which one a literal path reaches first. Nothing to keep in step, and
        it covers endpoints that do not exist yet.
        """
        from fastapi.routing import APIRoute

        from toktok.config import get_settings
        from toktok.main import create_app, sio

        app = create_app(settings=get_settings(), sio=sio)
        # `APIRoute`, not `BaseRoute`. `app.routes` is typed as the base,
        # which has neither `path` nor `methods` — the `getattr` below was
        # already working around that for one of the two, and the loop then
        # read both off it anyway. Narrowing once here answers both and
        # drops the websocket and static mounts, which have no methods to
        # shadow anything with.
        routes = [r for r in app.routes if isinstance(r, APIRoute) and r.path.startswith("/v1/")]

        shadowed: list[tuple[str, str, str]] = []
        for route in routes:
            path = route.path
            if "{" in path:
                continue
            for method in sorted(route.methods or set()):
                if method in ("HEAD", "OPTIONS"):
                    continue
                scope = {"type": "http", "path": path, "method": method}
                first = next(
                    (r for r in routes if r.matches(scope)[0].value == 2),
                    None,
                )
                if first is not None and first.path != path:
                    shadowed.append((method, path, first.path))

        assert shadowed == [], (
            "these literal paths are matched by a parameterised route declared "
            f"above them, and will never be reached: {shadowed}"
        )


@pytest.mark.integration
class TestTheFlagReachesTheClient:
    async def test_the_profile_says_which_navigation_to_draw(
        self, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Carried on `/users/me`, which every client already fetches.

        A second request just to find out which screen to draw is a frame of
        the wrong one.
        """
        session = await register(client, email="flag@example.com", display_name="F")

        off = await client.get("/v1/users/me", headers=auth_headers(session))
        assert off.status_code == 200, off.text
        assert off.json()["obligations_ui"] is False

        monkeypatch.setenv("TOKTOK_OBLIGATIONS_UI_FOR_ALL", "true")
        get_settings.cache_clear()
        try:
            on = await client.get("/v1/users/me", headers=auth_headers(session))
            assert on.json()["obligations_ui"] is True
        finally:
            monkeypatch.delenv("TOKTOK_OBLIGATIONS_UI_FOR_ALL", raising=False)
            get_settings.cache_clear()

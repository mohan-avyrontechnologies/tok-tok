"""Typing "Call the bank" should write down a task, not ask what time.

Reported after the open-task work shipped: the recorded path had been
creating plain timeless tasks all along, and the typed box still answered
"When would you like to be reminded?" — two rules for one thing, and the
typed one asking for something the person did not have.

Two separate causes, and the first is the bigger of them.

**A phrase with no "remind me" in it came back `unknown`.** "Call the bank"
is the commonest thing anybody types into a task box, and the parser only
recognised a request when it found a reminder instruction. The client then
said it did not sound like a reminder and suggested the longer phrasing —
the product asking somebody to talk to it in its own words.

**A request with no time came back as a question.** The place branch had
already established that a request with no clock in it is not an incomplete
request; "no time at all" had not been given the same treatment.

The thing these tests guard hardest is what a bare phrase must *not* lose.
The first fix returned a task immediately on finding no instruction, which
skipped every bit of parsing below it — so "Call the bank at 6" became a
timeless task called "Call the bank at 6", and three precise requests turned
into three vague ones.
"""

from __future__ import annotations

import datetime as dt

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import auth_headers, register
from toktok.core.reminders import parse
from toktok.db.models import Obligation
from toktok.db.session import session_scope

pytestmark = pytest.mark.integration

NOW = dt.datetime(2026, 10, 27, 10, 0, tzinfo=dt.UTC)
ZONE = "Asia/Kolkata"


def read(said: str) -> object:
    return parse(said, now=NOW, timezone=ZONE)


class TestABarePhraseIsATask:
    def test_the_reported_sentence(self) -> None:
        found = read("Call the bank")

        assert found.action == "create_task"  # type: ignore[attr-defined]
        assert found.title == "Call the bank"  # type: ignore[attr-defined]
        assert found.needs_clarification is False  # type: ignore[attr-defined]

    def test_with_remind_me_in_front_of_it_too(self) -> None:
        # The same answer either way. Somebody who types the longer phrasing
        # has not asked for a different thing.
        found = read("remind me to call the bank")

        assert found.action == "create_task"  # type: ignore[attr-defined]
        assert found.title == "Call the bank"  # type: ignore[attr-defined]

    def test_a_longer_sentence_keeps_its_words(self) -> None:
        found = read("Call the bank about what they charged")

        assert found.action == "create_task"  # type: ignore[attr-defined]
        assert found.title == "Call the bank about what they charged"  # type: ignore[attr-defined]


class TestWhatABarePhraseMustNotLose:
    """The regression the first attempt at this introduced.

    Returning a task the moment no instruction was found skipped the clock,
    the date, the recurrence and the place — all of which sit below that
    point. Three precise requests became three vague ones, silently.
    """

    def test_a_clock_in_a_bare_phrase_still_makes_a_reminder(self) -> None:
        found = read("Call the bank at 6")

        assert found.action == "create"  # type: ignore[attr-defined]
        assert found.title == "Call the bank"  # type: ignore[attr-defined]
        assert found.due_at is not None  # type: ignore[attr-defined]

    def test_a_date_and_a_clock_in_a_bare_phrase(self) -> None:
        found = read("Call the bank tomorrow at 11am")

        assert found.action == "create"  # type: ignore[attr-defined]
        assert found.due_at is not None  # type: ignore[attr-defined]
        assert found.title == "Call the bank"  # type: ignore[attr-defined]

    def test_a_recurrence_in_a_bare_phrase(self) -> None:
        found = read("Pay the rent every month on the 5th")

        assert found.action == "create"  # type: ignore[attr-defined]
        assert found.recurrence is not None  # type: ignore[attr-defined]
        assert found.title == "Pay the rent"  # type: ignore[attr-defined]

    def test_a_day_with_no_hour_still_asks_which_hour(self) -> None:
        """ "Tomorrow" is not "no time". It is an incomplete one.

        An open task would start asking in an hour — today — which ignores
        the one piece of timing they did give. Asking which hour is
        answering them rather than overriding them, and it is the one case
        where the question is still the right response.
        """
        found = read("Call the bank tomorrow")

        assert found.action == "create"  # type: ignore[attr-defined]
        assert found.needs_clarification is True  # type: ignore[attr-defined]
        assert "time" in found.question  # type: ignore[attr-defined]


class TestWhatIsStillNotATask:
    def test_a_listing_command(self) -> None:
        assert read("show my reminders").action == "list_upcoming"  # type: ignore[attr-defined]

    def test_a_management_command(self) -> None:
        assert read("cancel the electricity bill").action == "cancel"  # type: ignore[attr-defined]

    @pytest.mark.parametrize(
        "asked",
        [
            "what is on today",
            "What is on today?",
            "Will the bank call back?",
            "how many are left",
            "tell me what is due",
        ],
    )
    def test_a_question(self, asked: str) -> None:
        """A question is not a thing to do.

        `_parse_management` catches the listing phrasings it knows; this is
        the backstop for the rest. Without it, anything those patterns miss
        reaches the time parser and comes out as a reminder named after the
        question — a worse answer than not understanding, because it leaves a
        row behind.
        """
        assert read(asked).action == "unknown"  # type: ignore[attr-defined]

    def test_a_question_word_inside_a_task_is_not_a_question(self) -> None:
        # The reason the pattern is anchored to the start. "Call the bank
        # about what they charged" contains "what" and is plainly a task.
        assert read("Call the bank about what they charged").action == "create_task"  # type: ignore[attr-defined]

    @pytest.mark.parametrize("filler", ["ok", "thanks", "...", "   "])
    def test_filler(self, filler: str) -> None:
        # A task called "ok" is not what anybody typing that wanted.
        assert read(filler).action == "unknown"  # type: ignore[attr-defined]


class TestWritingItDown:
    async def test_the_endpoint_creates_an_open_task(self, client: AsyncClient) -> None:
        session = await register(client, email="typed@example.com", display_name="Anil")

        made = await client.post(
            "/v1/obligations",
            json={"task": "Call the bank"},
            headers=auth_headers(session),
        )

        assert made.status_code == 201, made.text
        body = made.json()
        assert body["task"] == "Call the bank"
        assert body["deadline_at"] is None
        assert body["trigger"] == "none"

    async def test_it_is_scheduled_rather_than_silent(self, client: AsyncClient) -> None:
        """The whole point of the fix meeting the whole point of the feature.

        A typed task with no time is exactly the row the open-task delay
        exists for, so it has to come out of this endpoint with a reminder on
        it — and no deadline, because nobody said one.
        """
        session = await register(client, email="typed-sched@example.com", display_name="Anil")

        made = await client.post(
            "/v1/obligations",
            json={"task": "Call the bank"},
            headers=auth_headers(session),
        )

        async with session_scope() as db:
            row = await db.scalar(select(Obligation).where(Obligation.id == made.json()["id"]))
        assert row is not None
        assert row.next_reminder_at is not None
        assert row.deadline_at is None

    async def test_it_honours_the_setting(self, client: AsyncClient) -> None:
        session = await register(client, email="typed-set@example.com", display_name="Anil")
        await client.patch(
            "/v1/users/me",
            json={"open_task_reminders": "when_i_ask"},
            headers=auth_headers(session),
        )

        made = await client.post(
            "/v1/obligations",
            json={"task": "Call the bank"},
            headers=auth_headers(session),
        )

        async with session_scope() as db:
            row = await db.scalar(select(Obligation).where(Obligation.id == made.json()["id"]))
        assert row is not None
        assert row.next_reminder_at is None

    async def test_a_typed_task_is_not_undoable(self, client: AsyncClient) -> None:
        """Nobody acted on their behalf, so there is nothing to undo.

        "Undo" is the word for a thing the product did by itself. For
        something somebody just typed it is the wrong word, and Delete —
        which is on every row — is the right one.
        """
        session = await register(client, email="typed-undo@example.com", display_name="Anil")

        made = await client.post(
            "/v1/obligations",
            json={"task": "Call the bank"},
            headers=auth_headers(session),
        )

        body = made.json()
        assert body["auto"] is False
        assert body["undoable"] is False

    async def test_the_importance_comes_through(self, client: AsyncClient) -> None:
        session = await register(client, email="typed-imp@example.com", display_name="Anil")

        made = await client.post(
            "/v1/obligations",
            json={"task": "Take the tablets", "importance": "medical"},
            headers=auth_headers(session),
        )

        assert made.json()["importance"] == "medical"

    async def test_an_importance_nobody_has_heard_of_is_not_a_422(
        self, client: AsyncClient
    ) -> None:
        # A client one version ahead should get a normal task, not a refusal
        # in the middle of writing one down.
        session = await register(client, email="typed-odd@example.com", display_name="Anil")

        made = await client.post(
            "/v1/obligations",
            json={"task": "Call the bank", "importance": "extremely"},
            headers=auth_headers(session),
        )

        assert made.status_code == 201, made.text
        assert made.json()["importance"] == "normal"

    async def test_a_blank_task_is_refused(self, client: AsyncClient) -> None:
        session = await register(client, email="typed-blank@example.com", display_name="Anil")

        refused = await client.post(
            "/v1/obligations",
            json={"task": "   "},
            headers=auth_headers(session),
        )

        assert refused.status_code == 422, refused.text

    async def test_two_typed_tasks_with_the_same_words_both_exist(
        self, client: AsyncClient
    ) -> None:
        """Because somebody may really want two.

        The duplicate guard keys on the source, and each typed task gets its
        own `source_id` — so writing "call the bank" twice is two tasks,
        which is right: a person typing the same words a day apart means it
        twice. A recording read twice is the case the guard is for, and that
        one shares a `source_id`.
        """
        session = await register(client, email="typed-twice@example.com", display_name="Anil")

        first = await client.post(
            "/v1/obligations", json={"task": "Call the bank"}, headers=auth_headers(session)
        )
        second = await client.post(
            "/v1/obligations", json={"task": "Call the bank"}, headers=auth_headers(session)
        )

        assert first.status_code == 201, first.text
        assert second.status_code == 201, second.text
        assert first.json()["id"] != second.json()["id"]

    async def test_it_lands_in_the_list(self, client: AsyncClient) -> None:
        session = await register(client, email="typed-view@example.com", display_name="Anil")

        await client.post(
            "/v1/obligations", json={"task": "Call the bank"}, headers=auth_headers(session)
        )

        views = await client.get("/v1/obligations/views", headers=auth_headers(session))

        assert views.status_code == 200, views.text
        assert "Call the bank" in [item["title"] for item in views.json()["mine"]]

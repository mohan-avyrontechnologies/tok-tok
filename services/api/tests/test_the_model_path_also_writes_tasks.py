"""The parser that actually runs in production.

`ReminderService.understand` asks a model and falls back to the rules only
when there is no model configured. Production has one — `TOKTOK_LLM_DRIVER`
is `google` — and the test suite does not, so every test written against
`rules.parse` exercises the path that production never takes.

Which is how "Call the bank" shipped twice still asking what time. The rules
learned that a sentence with no time and no place is a task; the model path
did not, and `_from_model` carried a line that *forced* `needs_clarification`
true for exactly that shape — overriding whatever the model answered. The
question the reporter saw was in the model's own words, generated from a
prompt that said to ask.

So these drive `understand` with a stubbed model, which is the only way to
reach `_from_model` at all. The thing they pin hardest is the coercion: the
answer is normalised rather than trusted, because a prompt is a request and a
model will sometimes answer the way it was asked to last month. Believing it
costs silence, which is the failure this whole feature exists to remove.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import register
from tests.fake_llm import FakeLlmBase
from toktok.config import get_settings
from toktok.db.session import session_scope
from toktok.modules.reminders.service import ReminderService
from toktok.providers.interfaces import StructuredResult

pytestmark = pytest.mark.integration

NOW = dt.datetime(2026, 10, 27, 16, 48, tzinfo=dt.UTC)


class ModelSays(FakeLlmBase):
    """A model that answers exactly what the test puts in its mouth.

    `name` is not "stub", which is the whole point: `understand` takes the
    rules path for a stub and the model path for anything else, so a double
    called "stub" would test the wrong half.
    """

    name = "pretend-gemini"

    def __init__(self, **answer: Any) -> None:
        self.answer = answer
        self.prompts: list[str] = []

    async def extract(
        self, *, system: str, prompt: str, schema: dict[str, Any], max_tokens: int = 1024
    ) -> StructuredResult:
        self.prompts.append(system)
        return StructuredResult(data=self.answer, model=self.name, input_tokens=1, output_tokens=1)


async def understood(user_id: str, llm: ModelSays) -> Any:
    async with session_scope() as db:
        return await ReminderService(db, get_settings(), llm).understand(
            user_id=user_id, text="Call the bank", timezone="Asia/Kolkata", now=NOW
        )


class TestTheReportedBug:
    async def test_a_model_saying_it_needs_a_time_is_overruled(self, client: AsyncClient) -> None:
        """The exact shape that shipped twice.

        The model answers `create` with a null time and
        `needs_clarification: true`, carrying its own question — which is
        what the reporter saw at 10:18 pm. It is a task, and the server says
        so regardless.
        """
        session = await register(client, email="mp1@example.com", display_name="Anil")

        found = await understood(
            session["user"]["id"],
            ModelSays(
                action="create",
                title="Call the bank",
                due_at=None,
                needs_clarification=True,
                question="When would you like to be reminded to call the bank?",
            ),
        )

        assert found.action == "create_task"
        assert found.needs_clarification is False
        assert found.due_at is None
        assert found.title == "Call the bank"

    async def test_a_model_that_answers_correctly_is_believed(self, client: AsyncClient) -> None:
        session = await register(client, email="mp2@example.com", display_name="Anil")

        found = await understood(
            session["user"]["id"],
            ModelSays(action="create_task", title="Call the bank", needs_clarification=False),
        )

        assert found.action == "create_task"
        assert found.needs_clarification is False

    async def test_the_prompt_tells_it_the_new_rule(self, client: AsyncClient) -> None:
        """The prompt and the coercion both, rather than either alone.

        The coercion is what makes the behaviour certain; the prompt is what
        stops the model wasting a field on a question nobody will read, and
        what gets `date_without_time` filled in at all.
        """
        session = await register(client, email="mp3@example.com", display_name="Anil")
        llm = ModelSays(action="create_task", title="Call the bank")

        await understood(session["user"]["id"], llm)

        system = llm.prompts[0]
        assert "create_task" in system
        assert "NEITHER a time nor a place" in system
        assert "date_without_time" in system


class TestWhatTheModelPathStillAsksAbout:
    async def test_a_day_with_no_hour(self, client: AsyncClient) -> None:
        """The one genuinely incomplete case, on this path too.

        "Remind me tomorrow" named part of a time. A task would start asking
        today, which ignores the half they gave — so the missing hour is
        worth asking for, and `date_without_time` is how the model says a
        day was named.
        """
        session = await register(client, email="mp4@example.com", display_name="Anil")

        found = await understood(
            session["user"]["id"],
            ModelSays(
                action="create",
                title="Call the bank",
                due_at=None,
                date_without_time=True,
                needs_clarification=True,
                question="What time tomorrow?",
            ),
        )

        assert found.action == "create"
        assert found.needs_clarification is True

    async def test_a_day_with_no_hour_asks_even_if_the_model_forgot_to_say_so(
        self, client: AsyncClient
    ) -> None:
        # Belt and braces in the other direction. The model flagged the
        # partial date but answered `needs_clarification: false`; the half
        # time still has to be asked about.
        session = await register(client, email="mp5@example.com", display_name="Anil")

        found = await understood(
            session["user"]["id"],
            ModelSays(
                action="create",
                title="Call the bank",
                due_at=None,
                date_without_time=True,
                needs_clarification=False,
            ),
        )

        assert found.action == "create"
        assert found.needs_clarification is True


class TestWhatTheModelPathLeavesAlone:
    async def test_a_time_is_still_a_reminder(self, client: AsyncClient) -> None:
        session = await register(client, email="mp6@example.com", display_name="Anil")

        found = await understood(
            session["user"]["id"],
            ModelSays(
                action="create",
                title="Call the bank",
                due_at="2026-10-27T18:00:00+05:30",
            ),
        )

        assert found.action == "create"
        assert found.due_at is not None
        assert found.needs_clarification is False

    async def test_a_place_is_still_a_reminder(self, client: AsyncClient) -> None:
        # The branch this sits beside, and the one that established the
        # argument: a request naming a doorway and no clock is complete.
        session = await register(client, email="mp7@example.com", display_name="Anil")

        found = await understood(
            session["user"]["id"],
            ModelSays(action="create", title="Buy milk", due_at=None, place_text="the chemist"),
        )

        assert found.action == "create"
        assert found.place_text == "the chemist"
        assert found.needs_clarification is False

    async def test_a_listing_is_still_a_listing(self, client: AsyncClient) -> None:
        session = await register(client, email="mp8@example.com", display_name="Anil")

        found = await understood(session["user"]["id"], ModelSays(action="list_today"))

        assert found.action == "list_today"

    async def test_an_unreadable_answer_falls_back_to_the_rules(self, client: AsyncClient) -> None:
        """And the rules now agree, which is the point of fixing both.

        `_from_model` returns None for an action it does not recognise and
        `understand` re-parses with the rules. Before this, the two halves
        disagreed about the same sentence — so which parser ran decided
        whether the product asked a question.
        """
        session = await register(client, email="mp9@example.com", display_name="Anil")

        found = await understood(session["user"]["id"], ModelSays(action="nonsense"))

        assert found.action == "create_task"
        assert found.needs_clarification is False


class TestTheSchemaLetsItSaySo:
    def test_create_task_is_in_the_enum(self) -> None:
        """Otherwise the model cannot answer it at all.

        The extraction is schema-constrained, so an action missing from the
        enum is an action that can never come back — the prompt would ask for
        something the response format forbids.
        """
        from toktok.core.reminders import REMINDER_SCHEMA

        properties = REMINDER_SCHEMA["properties"]
        assert isinstance(properties, dict)
        action = properties["action"]
        assert isinstance(action, dict)
        assert "create_task" in action["enum"]

    def test_the_partial_date_flag_is_in_the_schema(self) -> None:
        from toktok.core.reminders import REMINDER_SCHEMA

        properties = REMINDER_SCHEMA["properties"]
        assert isinstance(properties, dict)
        assert "date_without_time" in properties

"""The chat engine, end to end against a real database.

Infrastructure-marked: these write rows, and the behaviour worth testing is
what ends up in them. The model is stubbed — what is under test is the
machinery around it, which is where every decision lives that the model
cannot make for itself: who gets reminded, when, what closes a watch, and
what happens twice when a job runs twice.

The tests are written around the failures that would be invisible in
production:

- a promise reminding the wrong person
- a watch that survives the reply that settled it, and nags anyway
- one sentence becoming two promises because a job retried
- a group quietly being read when nobody asked for that
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import auth_headers, open_direct, register
from tests.fake_llm import FakeLlmBase
from toktok.config import get_settings
from toktok.core.ids import new_id
from toktok.db.models import (
    Conversation,
    Message,
    MessageIntent,
    Obligation,
    Reminder,
    ReplyWatch,
)
from toktok.db.session import session_scope
from toktok.modules.assist.service import AssistService
from toktok.modules.reminders.service import ReminderService
from toktok.providers.interfaces import StructuredResult

pytestmark = pytest.mark.integration


class FakeLlm(FakeLlmBase):
    """Answers whatever the test told it to, and counts the asking."""

    name = "fake"

    def __init__(self, answer: dict[str, Any]) -> None:
        self.answer = answer
        self.calls = 0

    async def extract(self, **_: Any) -> StructuredResult:
        self.calls += 1
        return StructuredResult(data=self.answer, model="fake-1", input_tokens=10, output_tokens=5)

    async def embed(self, *args: Any, **kwargs: Any) -> list[list[float]]:
        raise AssertionError("the assist engine must never embed")

    async def read_file(self, *args: Any, **kwargs: Any) -> str:
        raise AssertionError("the assist engine must never read images")

    async def read_audio(self, *args: Any, **kwargs: Any) -> str:
        raise AssertionError("the assist engine must never transcribe")


def a_promise(due_at: dt.datetime, *, confidence: float = 0.95) -> dict[str, Any]:
    return {
        "kind": "promise",
        "confidence": confidence,
        "summary": "the application",
        "due_at": due_at.isoformat(),
    }


A_QUESTION: dict[str, Any] = {
    "kind": "reply_required",
    "confidence": 0.95,
    "summary": "the login logic",
    "due_at": None,
}


async def say(client: AsyncClient, session: dict[str, Any], conversation_id: str, body: str) -> str:
    response = await client.post(
        f"/v1/conversations/{conversation_id}/messages",
        json={"type": "text", "body": body},
        headers=auth_headers(session),
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def run_engine(
    message_id: str, llm: FakeLlm, *, obligations_notify: bool = False
) -> MessageIntent | None:
    """The worker's job, without the worker.

    `obligations_notify=False` by default, which is this file's subject: the
    reply-watch-and-reminder path as it behaves when it is the one delivering.
    It is retired in the default configuration — the obligation engine nudges
    instead — but turning the switch back off is the product's complete and
    immediate revert, so "the old path still works" has to stay a tested
    claim rather than an assumption about code nobody exercises.

    `TestTheOldPathIsRetired` below covers the other setting.
    """
    settings = get_settings().model_copy(update={"obligations_notify": obligations_notify})
    async with session_scope() as db:
        message = await db.get(Message, message_id)
        assert message is not None
        service = AssistService(db, llm, ReminderService(db, settings, llm))
        await service.close_watches(
            conversation_id=message.conversation_id, sender_id=message.sender_id or ""
        )
        return await service.read_message(message_id)


async def a_watch_left_open(
    conversation_id: str, message_id: str, asker: dict[str, Any], awaited: dict[str, Any]
) -> None:
    """One open reply watch, as an older build would have written it.

    Seeded rather than produced, because nothing produces one any more. The
    code that closes them still runs and production still holds one open, so
    this is what gives it something to close.
    """
    async with session_scope() as db:
        db.add(
            ReplyWatch(
                id=new_id(),
                conversation_id=conversation_id,
                message_id=message_id,
                asker_id=asker["user"]["id"],
                awaited_id=awaited["user"]["id"],
                status="open",
            )
        )


async def reminders_for(user_id: str) -> list[Reminder]:
    async with session_scope() as db:
        return list(
            await db.scalars(
                select(Reminder).where(Reminder.user_id == user_id).order_by(Reminder.due_at)
            )
        )


class TestAReplyClosesAWatchLeftBehind:
    """`close_watches` still runs, and still has one row it could close.

    Nothing creates a reply watch any more — item 7, stage 7 deleted the
    path that did — but production holds one that is still open, from 27
    September, and a reply from that person should still settle it. So the
    watch is seeded here rather than created through the engine, which is
    the honest shape of the test now: this is code that exists to finish
    what an older version started.

    It goes when `reply_watches` does.
    """

    async def test_answering_closes_it(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        abhi = await register(second_device, email="abhi@example.com", display_name="Abhi")
        conversation = await open_direct(client, mohan, abhi["user"]["id"])
        asked = await say(client, mohan, conversation["id"], "did you finish the login logic?")
        await a_watch_left_open(conversation["id"], asked, mohan, abhi)

        replied = await say(second_device, abhi, conversation["id"], "yes, pushed it this morning")
        await run_engine(
            replied, FakeLlm({"kind": "none", "confidence": 0.9, "summary": "", "due_at": None})
        )

        async with session_scope() as db:
            watch = (await db.scalars(select(ReplyWatch))).one()
        assert watch.status == "answered"
        assert watch.answered_at is not None

    async def test_the_asker_talking_again_does_not_close_it(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Mohan following up with "any update?" must not settle his own
        question."""
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        abhi = await register(second_device, email="abhi@example.com", display_name="Abhi")
        conversation = await open_direct(client, mohan, abhi["user"]["id"])
        asked = await say(client, mohan, conversation["id"], "did you finish the login logic?")
        await a_watch_left_open(conversation["id"], asked, mohan, abhi)

        again = await say(client, mohan, conversation["id"], "just checking in on this")
        await run_engine(
            again, FakeLlm({"kind": "none", "confidence": 0.9, "summary": "", "due_at": None})
        )

        async with session_scope() as db:
            watch = (await db.scalars(select(ReplyWatch))).one()
        assert watch.status == "open"


class TestTheCheapRefusals:
    async def test_a_message_is_never_read_twice(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """A retried job must not pay for the call again, nor turn one
        sentence into two promises."""
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        abhi = await register(second_device, email="abhi@example.com", display_name="Abhi")
        conversation = await open_direct(client, mohan, abhi["user"]["id"])

        due = dt.datetime.now(dt.UTC) + dt.timedelta(hours=6)
        llm = FakeLlm(a_promise(due))
        message_id = await say(client, mohan, conversation["id"], "I'll send the report by 5pm")

        await run_engine(message_id, llm)
        await run_engine(message_id, llm)
        await run_engine(message_id, llm)

        assert llm.calls == 1
        # Counted in readings rather than reminders. This path stopped
        # creating reminders at stage 7; what must not happen twice is the
        # *reading*, which is the expensive half and the one with a record.
        async with session_scope() as db:
            readings = list(await db.scalars(select(MessageIntent)))
        assert len(readings) == 1

    async def test_ordinary_chat_never_reaches_the_model(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        abhi = await register(second_device, email="abhi@example.com", display_name="Abhi")
        conversation = await open_direct(client, mohan, abhi["user"]["id"])

        llm = FakeLlm(A_QUESTION)
        message_id = await say(client, mohan, conversation["id"], "sounds good to me")
        intent = await run_engine(message_id, llm)

        assert llm.calls == 0
        # Recorded anyway: examined-and-empty is a different thing from
        # never-examined, and only the record can tell them apart.
        assert intent is not None
        assert intent.kind == "none"

    async def test_an_unsure_model_creates_nothing(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        abhi = await register(second_device, email="abhi@example.com", display_name="Abhi")
        conversation = await open_direct(client, mohan, abhi["user"]["id"])

        due = dt.datetime.now(dt.UTC) + dt.timedelta(hours=6)
        message_id = await say(client, mohan, conversation["id"], "I'll send the report by 5pm")
        intent = await run_engine(message_id, FakeLlm(a_promise(due, confidence=0.4)))

        assert intent is not None
        assert intent.kind == "none"
        assert intent.confidence == pytest.approx(0.4)
        assert await reminders_for(abhi["user"]["id"]) == []

    async def test_a_model_inventing_a_promise_is_overruled(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The gate saw a question and no time. A model calling that a
        promise has invented a deadline, which is the one thing it was told
        never to do."""
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        abhi = await register(second_device, email="abhi@example.com", display_name="Abhi")
        conversation = await open_direct(client, mohan, abhi["user"]["id"])

        due = dt.datetime.now(dt.UTC) + dt.timedelta(hours=6)
        message_id = await say(
            client, mohan, conversation["id"], "have you finished the login logic?"
        )
        intent = await run_engine(message_id, FakeLlm(a_promise(due)))

        assert intent is not None
        assert intent.kind == "none"
        assert await reminders_for(abhi["user"]["id"]) == []


class TestGroupsAreReadToo:
    """This class was `TestGroupsAreNotReadUnlessAsked`.

    A group was left alone by default, on the reasoning that a group is where
    a casual aside becomes a tracked commitment in front of other people and
    that should be asked for rather than assumed. The hazard was real and it
    was two separate things — work landing on somebody who was never
    addressed, and somebody being chased over a throwaway line — and both are
    closed in the engine now rather than by keeping groups silent. See
    `assist_is_on`.

    What survives is the switch, and the property that made groups safe
    enough to turn on: nobody is nudged about a question asked of the room.
    """

    async def test_a_group_is_read_by_default(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        await register(second_device, email="abhi@example.com", display_name="Abhi")
        created = await client.post(
            "/v1/groups", json={"title": "Design"}, headers=auth_headers(mohan)
        )
        assert created.status_code == 201, created.text
        conversation_id = created.json()["id"]

        llm = FakeLlm(A_QUESTION)
        message_id = await say(client, mohan, conversation_id, "have you finished the login logic?")
        intent = await run_engine(message_id, llm)

        assert intent is not None
        assert llm.calls == 1
        # Read, and nobody is nudged: the question was asked of the room and
        # guessing who owes the answer would chase the wrong person. This is
        # the property that made turning groups on safe, so it is asserted
        # here rather than only in the switched-on case below.
        async with session_scope() as db:
            assert list(await db.scalars(select(ReplyWatch))) == []

    async def test_a_group_switched_off_is_not(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The switch is what is left of the old default, and it still works.

        Checked before the extraction, so a declined conversation costs
        nothing: a model call on every message of a chat somebody asked not
        to be read is both a bill and a claim the product has no business
        making.
        """
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        await register(second_device, email="abhi@example.com", display_name="Abhi")
        created = await client.post(
            "/v1/groups", json={"title": "Design"}, headers=auth_headers(mohan)
        )
        conversation_id = created.json()["id"]

        async with session_scope() as db:
            conversation = await db.get(Conversation, conversation_id)
            assert conversation is not None
            conversation.assist_enabled = False

        llm = FakeLlm(A_QUESTION)
        message_id = await say(client, mohan, conversation_id, "have you finished the login logic?")
        intent = await run_engine(message_id, llm)

        assert intent is None
        assert llm.calls == 0


class TestTheModelIsToldWhatNowIs:
    """Found against production, not in a test.

    Asked to read "I'll complete the application by tomorrow 11 AM", Gemini
    answered `2023-10-28T11:00:00` — confidently, with no offset, three
    years out of date. It had no clock, so "tomorrow" meant nothing to it,
    and a deadline is the whole of a promise.
    """

    async def test_the_prompt_carries_the_current_time_and_zone(self) -> None:
        from toktok.modules.assist.schemas import system_prompt

        prompt = system_prompt(now="2026-09-27T12:00:00+00:00", timezone="Asia/Kolkata")

        assert "2026-09-27T12:00:00+00:00" in prompt
        assert "Asia/Kolkata" in prompt
        assert "offset" in prompt

    async def test_a_deadline_with_no_offset_is_read_as_local(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The model is asked for an offset and does not always give one.
        Local is what it meant: reading 11 AM as UTC would move the promise
        into the middle of somebody's night."""
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        abhi = await register(second_device, email="abhi@example.com", display_name="Abhi")
        conversation = await open_direct(client, mohan, abhi["user"]["id"])

        # Naive, and far enough ahead to schedule in any zone.
        naive = (dt.datetime.now(dt.UTC) + dt.timedelta(days=1)).replace(tzinfo=None)
        message_id = await say(client, mohan, conversation["id"], "I'll send the report by 5pm")
        await run_engine(
            message_id,
            FakeLlm(
                {
                    "kind": "promise",
                    "confidence": 0.95,
                    "summary": "the report",
                    "due_at": naive.isoformat(),
                }
            ),
        )

        # Read and recorded rather than dropped, which is what used to
        # happen. Asserted on the intent now: this path no longer schedules,
        # and what the zone handling protects is the *deadline that gets
        # recorded* — the obligation engine reads the same message and acts
        # on it.
        async with session_scope() as db:
            reading = (await db.scalars(select(MessageIntent))).one()
        assert reading.kind == "promise"
        assert reading.payload.get("due_at")

    async def test_a_deadline_the_model_invented_in_the_past_is_refused(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The exact production failure. A confident answer is still wrong
        if it is three years old, and nothing should be scheduled for it."""
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        abhi = await register(second_device, email="abhi@example.com", display_name="Abhi")
        conversation = await open_direct(client, mohan, abhi["user"]["id"])

        message_id = await say(client, mohan, conversation["id"], "I'll send the report by 5pm")
        intent = await run_engine(
            message_id,
            FakeLlm(
                {
                    "kind": "promise",
                    "confidence": 0.95,
                    "summary": "the report",
                    "due_at": "2023-10-28T11:00:00",
                }
            ),
        )

        assert intent is not None
        assert await reminders_for(mohan["user"]["id"]) == []
        assert await reminders_for(abhi["user"]["id"]) == []


class TestTheSwitch:
    """Whether a conversation is read at all, and who decides."""

    async def test_a_direct_chat_is_read_by_default(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        abhi = await register(second_device, email="abhi@example.com", display_name="Abhi")
        conversation = await open_direct(client, mohan, abhi["user"]["id"])

        listing = await client.get("/v1/conversations", headers=auth_headers(mohan))
        found = next(c for c in listing.json()["conversations"] if c["id"] == conversation["id"])

        assert found["assist_enabled"] is True

    async def test_a_group_is_too(self, client: AsyncClient) -> None:
        """This asserted `False`, and the default changed.

        A group was not read because that is where a casual aside becomes a
        tracked commitment in front of other people. What made it unsafe was
        work landing on somebody who was never addressed, and both halves of
        that are closed in the engine now rather than by keeping groups
        silent — see `assist_is_on`. A commitment made in the chat most
        people use for work is the one the product most needs to catch.
        """
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        created = await client.post(
            "/v1/groups", json={"title": "Design"}, headers=auth_headers(mohan)
        )

        listing = await client.get("/v1/conversations", headers=auth_headers(mohan))
        found = next(c for c in listing.json()["conversations"] if c["id"] == created.json()["id"])

        assert found["assist_enabled"] is True

    async def test_switching_off_a_direct_chat_stops_it_being_read(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        abhi = await register(second_device, email="abhi@example.com", display_name="Abhi")
        conversation = await open_direct(client, mohan, abhi["user"]["id"])

        off = await client.put(
            f"/v1/conversations/{conversation['id']}/assist",
            json={"enabled": False},
            headers=auth_headers(mohan),
        )
        assert off.status_code == 200
        assert off.json()["assist_enabled"] is False

        llm = FakeLlm(A_QUESTION)
        message_id = await say(
            client, mohan, conversation["id"], "have you finished the login logic?"
        )

        assert await run_engine(message_id, llm) is None
        assert llm.calls == 0

    async def test_null_restores_the_default_rather_than_meaning_off(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """Somebody who switches it off and changes their mind should get
        back to "whatever the product decides", not be stuck with a choice
        they made once."""
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        abhi = await register(second_device, email="abhi@example.com", display_name="Abhi")
        conversation = await open_direct(client, mohan, abhi["user"]["id"])

        await client.put(
            f"/v1/conversations/{conversation['id']}/assist",
            json={"enabled": False},
            headers=auth_headers(mohan),
        )
        back = await client.put(
            f"/v1/conversations/{conversation['id']}/assist",
            json={"enabled": None},
            headers=auth_headers(mohan),
        )

        assert back.json()["assist_enabled"] is True

    async def test_a_stranger_cannot_touch_it(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        abhi = await register(second_device, email="abhi@example.com", display_name="Abhi")
        conversation = await open_direct(client, mohan, abhi["user"]["id"])
        intruder = await register(client, email="nosy@example.com", display_name="Nosy")

        response = await client.put(
            f"/v1/conversations/{conversation['id']}/assist",
            json={"enabled": False},
            headers=auth_headers(intruder),
        )

        # Not 403: confirming the conversation exists is itself a leak.
        assert response.status_code == 404


class TestTheMarkerIsVisible:
    """The line between an assistant and surveillance is whether the person
    can see it happen."""

    async def test_a_message_that_created_a_commitment_carries_a_mark(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        abhi = await register(second_device, email="abhi@example.com", display_name="Abhi")
        conversation = await open_direct(client, mohan, abhi["user"]["id"])

        message_id = await say(
            client, mohan, conversation["id"], "have you finished the login logic?"
        )
        await run_engine(message_id, FakeLlm(A_QUESTION))

        page = await client.get(
            f"/v1/conversations/{conversation['id']}/messages", headers=auth_headers(mohan)
        )
        message = next(m for m in page.json()["messages"] if m["id"] == message_id)

        assert message["assist"] is not None
        assert message["assist"]["kind"] == "reply_required"
        assert message["assist"]["summary"] == "the login logic"

    async def test_both_people_see_the_same_mark(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """A promise tracked on one person's phone and invisible on the
        other's is the surveillance version of this feature."""
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        abhi = await register(second_device, email="abhi@example.com", display_name="Abhi")
        conversation = await open_direct(client, mohan, abhi["user"]["id"])

        due = dt.datetime.now(dt.UTC) + dt.timedelta(hours=6)
        message_id = await say(client, mohan, conversation["id"], "I'll send the report by 5pm")
        await run_engine(message_id, FakeLlm(a_promise(due)))

        for viewer, device in ((mohan, client), (abhi, second_device)):
            page = await device.get(
                f"/v1/conversations/{conversation['id']}/messages", headers=auth_headers(viewer)
            )
            message = next(m for m in page.json()["messages"] if m["id"] == message_id)
            assert message["assist"]["kind"] == "promise"

    async def test_an_ordinary_message_carries_none(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """A badge on every line saying "no commitment here" would be worse
        than no feature at all."""
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        abhi = await register(second_device, email="abhi@example.com", display_name="Abhi")
        conversation = await open_direct(client, mohan, abhi["user"]["id"])

        message_id = await say(client, mohan, conversation["id"], "sounds good to me")
        await run_engine(message_id, FakeLlm(A_QUESTION))

        page = await client.get(
            f"/v1/conversations/{conversation['id']}/messages", headers=auth_headers(mohan)
        )
        message = next(m for m in page.json()["messages"] if m["id"] == message_id)

        assert message["assist"] is None


class TestTheOldPathIsRetired:
    """What `obligations_notify=True` does to this path. The switchover.

    One setting decides which of the two commitment paths delivers, and the
    property that matters is that it is genuinely *one*: there is no value that
    leaves both scheduling and none that leaves neither. Two systems nudging
    the same person about the same promise is the failure this ordering was
    designed to avoid; nobody nudging at all is the failure of getting the
    ordering wrong.

    The reading is not what was duplicated, so the reading does not stop.
    `message_intents` is still written — it is the audit trail, and the mark
    the thread shows beside a message — and the tests below assert that it
    survives, because retiring the visible half of the feature along with the
    scheduling would have been a silent regression in the UI.
    """

    async def test_a_question_creates_no_reminder_and_no_watch(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        abhi = await register(second_device, email="abhi@example.com", display_name="Abhi")
        conversation = await open_direct(client, mohan, abhi["user"]["id"])

        message_id = await say(
            client, mohan, conversation["id"], "Abhi, have you completed the login logic?"
        )
        intent = await run_engine(message_id, FakeLlm(A_QUESTION), obligations_notify=True)

        assert await reminders_for(abhi["user"]["id"]) == []
        assert await reminders_for(mohan["user"]["id"]) == []
        async with session_scope() as db:
            assert (await db.scalars(select(ReplyWatch))).all() == []

        # Still read, still recorded. The obligation engine is tracking the
        # same question with a state this path never had.
        assert intent is not None
        assert intent.kind == "reply_required"

    async def test_a_promise_creates_neither_of_its_two_reminders(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        abhi = await register(second_device, email="abhi@example.com", display_name="Abhi")
        conversation = await open_direct(client, mohan, abhi["user"]["id"])

        due = dt.datetime.now(dt.UTC) + dt.timedelta(days=1)
        message_id = await say(
            client, mohan, conversation["id"], "I will finish the application by tomorrow"
        )
        intent = await run_engine(message_id, FakeLlm(a_promise(due)), obligations_notify=True)

        # The heads-up before and the chase after: both the old path's, both
        # now the obligation engine's lead-time schedule.
        assert await reminders_for(mohan["user"]["id"]) == []
        assert await reminders_for(abhi["user"]["id"]) == []

        assert intent is not None
        assert intent.kind == "promise"

    async def test_the_mark_beside_the_message_survives(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The line between an assistant and surveillance is whether the
        person can see it happen, and that is this field."""
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        abhi = await register(second_device, email="abhi@example.com", display_name="Abhi")
        conversation = await open_direct(client, mohan, abhi["user"]["id"])

        message_id = await say(
            client, mohan, conversation["id"], "have you finished the login logic?"
        )
        await run_engine(message_id, FakeLlm(A_QUESTION), obligations_notify=True)

        page = await client.get(
            f"/v1/conversations/{conversation['id']}/messages", headers=auth_headers(mohan)
        )
        message = next(m for m in page.json()["messages"] if m["id"] == message_id)
        assert message["assist"] is not None
        assert message["assist"]["kind"] == "reply_required"

    async def test_a_reply_still_closes_what_the_old_path_left_open(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """The in-flight case, and the reason the closing half survived.

        Retirement was a guard, and the guard has now been deleted — nothing
        opens a watch any more. What is left is the other half: production
        holds one watch still open, from 27 September, and a reply from that
        person has to settle it. So the watch is seeded here rather than
        produced, which is the honest shape of the test now.

        The reminder it pointed at is gone with the path that made it, so
        only the watch is asserted. Both go when `reply_watches` does.
        """
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        abhi = await register(second_device, email="abhi@example.com", display_name="Abhi")
        conversation = await open_direct(client, mohan, abhi["user"]["id"])

        # Left open by a build that still created them.
        asked = await say(client, mohan, conversation["id"], "have you completed the login logic?")
        await a_watch_left_open(conversation["id"], asked, mohan, abhi)

        # Answered now.
        replied = await say(second_device, abhi, conversation["id"], "yes, pushed it this morning")
        await run_engine(
            replied,
            FakeLlm({"kind": "none", "confidence": 0.9, "summary": "", "due_at": None}),
            obligations_notify=True,
        )

        async with session_scope() as db:
            watch = (await db.scalars(select(ReplyWatch))).one()
            assert watch.status == "answered"

    async def test_a_reminder_somebody_set_themselves_is_nobody_elses_business(
        self, client: AsyncClient, second_device: AsyncClient
    ) -> None:
        """ "Remind me to call the dentist" has no assigner and nobody waiting.

        This asserted that such a reminder stayed in the `reminders` table,
        which stopped being the point at item 7 stage 4b: a reminder is now
        an obligation, deliberately, and the table it lives in was never what
        the test was about. What it was about survives unchanged — a thing
        somebody set for themselves does not acquire a second party, an
        acceptance to wait for, or an escalation path to anybody.
        """
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        await register(second_device, email="abhi@example.com", display_name="Abhi")

        created = await client.post(
            "/v1/reminders",
            json={
                "title": "Call the dentist",
                "due_at": (dt.datetime.now(dt.UTC) + dt.timedelta(days=1)).isoformat(),
            },
            headers=auth_headers(mohan),
        )
        assert created.status_code == 201, created.text

        listed = await client.get("/v1/reminders", headers=auth_headers(mohan))
        assert [r["title"] for r in listed.json()["reminders"]] == ["Call the dentist"]
        assert listed.json()["reminders"][0]["status"] == "pending"

        async with session_scope() as db:
            row = await db.get(Obligation, created.json()["id"])
            assert row is not None
            assert row.assigner_id is None
            assert row.waiting_ids == []
            assert row.conversation_id is None

    @pytest.mark.parametrize("notify", [True, False])
    async def test_chat_never_schedules_through_this_path(
        self, client: AsyncClient, second_device: AsyncClient, notify: bool
    ) -> None:
        """Under either setting, which is the change.

        This asserted the opposite half too — that the old path *did*
        schedule when the obligation engine was not delivering — and that
        was the guard keeping exactly one of the two systems nudging.
        `obligations_notify` has been on in production since the engine took
        over, so the other branch had not run for weeks, and item 7 stage 7
        deleted it. The setting no longer decides anything here.

        Still parametrised, because "no longer decides anything" is the
        claim: a reading under either value schedules nothing from chat. The
        obligation engine's half is asserted in
        `test_obligation_delivery.py`, which can count what it sends.
        """
        mohan = await register(client, email="mohan@example.com", display_name="Mohan")
        await register(second_device, email="abhi@example.com", display_name="Abhi")
        conversation = await open_direct(
            client,
            mohan,
            (await register(client, email="third@example.com", display_name="Third"))["user"]["id"],
        )

        due = dt.datetime.now(dt.UTC) + dt.timedelta(days=1)
        message_id = await say(
            client, mohan, conversation["id"], "I will finish the application by tomorrow"
        )
        await run_engine(message_id, FakeLlm(a_promise(due)), obligations_notify=notify)

        scheduled = [r for r in await reminders_for(mohan["user"]["id"]) if r.source_message_id]
        assert scheduled == [], f"obligations_notify={notify} left {len(scheduled)} reminders"
        async with session_scope() as db:
            assert (await db.scalars(select(ReplyWatch))).all() == []

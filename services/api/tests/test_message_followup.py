"""What happens after a message is sent, on every path that can send one.

A message spoken rather than typed was reaching the thread and then falling
out of the product entirely: never classified, so it had no category and no
label; never pushed, so no notification arrived on anybody's phone; never
announced, so there was no spoken line; never read for commitments. It just
turned up in the chat the next time the app was opened. Typed messages were
fine, which is why this survived a release — on production, typed messages
classified 3 for 3 and voice messages 0 for 11.

The cause was not a bug inside any of the follow-up work. It was that there
are three ways to send a message and each one had its own idea of what
followed:

    REST endpoint   push + commitments
    socket handler  push only
    voice routing   nothing at all

Three answers to one question. Nothing connects them, so nothing could
notice they disagreed, and adding a fourth send path would have invented a
fourth answer.

So the tests below come in two kinds. The first pins what follows a message.
The second pins that every path goes through the same door to get it — a
source-level check, because the drift was never visible from behaviour at
any single call site. Each path looked perfectly reasonable on its own.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from toktok import jobs

API = Path(jobs.__file__).resolve().parent

# Every place a person's message enters a conversation, and the function
# that puts it there. The group router also broadcasts a message, but a
# system line ("Asha added Ravi") is not somebody's message: it should not
# be pushed, classified or read, and it is deliberately absent here.
SEND_PATHS = [
    ("modules/messages/router.py", "the REST endpoint"),
    ("realtime/server.py", "the socket handler"),
    ("modules/ai_router/router.py", "voice routing"),
]


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, tuple[object, ...]]]:
    """Record what gets queued instead of reaching Redis."""
    calls: list[tuple[str, tuple[object, ...]]] = []

    async def fake_enqueue(task: str, *args: object) -> str:
        calls.append((task, args))
        return f"job-{len(calls)}"

    monkeypatch.setattr(jobs, "enqueue", fake_enqueue)
    return calls


#: What `enqueue` was called with: the job name, and its arguments.
#:
#: Named because it appears on nine fixtures. It was a bare `list`, which
#: `mypy` counts as an error and which also said nothing — the whole content
#: of these tests is *which* jobs were queued in what order.
Queued = list[tuple[str, tuple[str, ...]]]


class TestWhatFollowsAMessage:
    async def test_notifies_the_people_who_are_not_looking(self, queued: Queued) -> None:
        await jobs.after_message_sent("msg-1")
        assert (jobs.PUSH_MESSAGE, ("msg-1",)) in queued

    async def test_reads_it_for_commitments(self, queued: Queued) -> None:
        await jobs.after_message_sent("msg-1")
        assert (jobs.READ_FOR_COMMITMENTS, ("msg-1",)) in queued

    async def test_renders_it_for_readers_in_another_language(self, queued: Queued) -> None:
        await jobs.after_message_sent("msg-1")
        assert (jobs.TRANSLATE_MESSAGE, ("msg-1",)) in queued

    async def test_keeps_them_separate(self, queued: Queued) -> None:
        # Separate jobs, not one doing all three. Both the commitment read and
        # the translation are model calls; folding either into the push would
        # put a notification behind somebody else's promise, or behind a
        # translation provider.
        await jobs.after_message_sent("msg-1")
        assert [task for task, _ in queued] == [
            jobs.PUSH_MESSAGE,
            jobs.TRANSLATE_MESSAGE,
            jobs.READ_FOR_COMMITMENTS,
        ]

    async def test_pushes_first(self, queued: Queued) -> None:
        # The ordering is the point of the split: the notification is what
        # somebody is actually waiting for.
        await jobs.after_message_sent("msg-1")
        assert queued[0][0] == jobs.PUSH_MESSAGE

    async def test_does_not_raise_when_the_queue_is_down(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # `enqueue` logs and swallows its own failures, and this helper must
        # not reintroduce the raise: a Redis hiccup should cost a
        # notification, not the message somebody just sent.
        async def unavailable(task: str, *args: object) -> None:
            return None

        monkeypatch.setattr(jobs, "enqueue", unavailable)
        await jobs.after_message_sent("msg-1")


def _awaited_names(path: Path) -> set[str]:
    """Every function awaited anywhere in a module, by name."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Await) or not isinstance(node.value, ast.Call):
            continue
        func = node.value.func
        if isinstance(func, ast.Name):
            names.add(func.id)
        elif isinstance(func, ast.Attribute):
            names.add(func.attr)
    return names


class TestEverySendPathGoesThroughTheSameDoor:
    @pytest.mark.parametrize(("relative", "description"), SEND_PATHS)
    def test_calls_the_shared_helper(self, relative: str, description: str) -> None:
        awaited = _awaited_names(API / relative)
        assert "after_message_sent" in awaited, (
            f"{description} sends messages without the follow-up work. "
            "That is how voice messages came to be delivered and then "
            "dropped: no category, no label, no notification, no "
            "announcement, no commitment reading."
        )

    @pytest.mark.parametrize(("relative", "description"), SEND_PATHS)
    def test_does_not_queue_the_pieces_itself(self, relative: str, description: str) -> None:
        # The helper exists so there is one answer. A path that enqueues
        # `push_message` directly has started keeping its own, and will
        # drift away the next time something is added to the list.
        source = (API / relative).read_text(encoding="utf-8")
        for constant in ("PUSH_MESSAGE", "READ_FOR_COMMITMENTS", "TRANSLATE_MESSAGE"):
            assert constant not in source, (
                f"{description} names {constant} directly instead of calling "
                "after_message_sent. The three paths disagreeing about this "
                "is the whole bug."
            )

    def test_the_helper_queues_everything_the_paths_stopped_naming(self) -> None:
        # The paths no longer mention these jobs, so this is the only place
        # left that can lose one. Reading the source rather than the calls
        # catches a job being deleted from the helper as well as added.
        source = (API / "jobs.py").read_text(encoding="utf-8")
        helper = source.split("async def after_message_sent")[1]
        assert "PUSH_MESSAGE" in helper
        assert "READ_FOR_COMMITMENTS" in helper
        assert "TRANSLATE_MESSAGE" in helper

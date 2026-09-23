"""What a push notification says.

The fan-out itself needs Postgres and Redis and is covered by the
integration suite. What is worth testing without either is the wording,
because a notification body is the one string in this product that gets read
on a locked phone by whoever is holding it — and once it is wrong it is wrong
on a lock screen, which is not somewhere a bug can be quietly fixed later.
"""

from __future__ import annotations

from typing import Any

import pytest

from toktok_worker.main import WorkerSettings
from toktok_worker.tasks.push import MAX_BODY_CHARS, _body, _title


def message(**fields: Any) -> Any:
    """A stand-in with just the attributes the two formatters read."""
    defaults = {"type": "text", "body": None}
    return type("FakeMessage", (), {**defaults, **fields})()


def conversation(**fields: Any) -> Any:
    defaults = {"type": "direct", "title": None}
    return type("FakeConversation", (), {**defaults, **fields})()


class TestTitle:
    def test_a_direct_message_is_titled_with_the_sender(self) -> None:
        """The sender *is* the conversation; naming it twice says nothing."""
        assert _title("Uday", conversation()) == "Uday"

    def test_a_group_names_both(self) -> None:
        """ "Uday" over a notification from a group of nine says nothing
        about which nine."""
        assert _title("Uday", conversation(type="group", title="Design")) == "Uday · Design"

    def test_an_untitled_group_falls_back_to_the_sender(self) -> None:
        assert _title("Uday", conversation(type="group", title=None)) == "Uday"

    def test_a_deleted_sender_still_gets_a_title(self) -> None:
        """`sender_id` is ON DELETE SET NULL, so the profile can be gone."""
        assert _title(None, conversation()) == "Someone"


class TestBody:
    def test_text_is_shown_as_typed(self) -> None:
        assert _body(message(body="On my way")) == "On my way"

    def test_whitespace_only_text_is_not_an_empty_notification(self) -> None:
        assert _body(message(body="   \n ")) == "Sent a message"

    def test_a_missing_body_is_not_an_empty_notification(self) -> None:
        assert _body(message(body=None)) == "Sent a message"

    @pytest.mark.parametrize(
        ("kind", "expected"),
        [
            ("voice", "Sent a voice message"),
            ("image", "Sent a photo"),
            ("file", "Sent a file"),
        ],
    )
    def test_non_text_is_described_rather_than_transcribed(self, kind: str, expected: str) -> None:
        """A voice note's transcript does not go on a lock screen.

        It exists by the time this runs — the transcription pipeline has
        already produced English text and stored it on the message. Putting it
        in the notification would publish the contents of a private message to
        anyone who can see the phone.
        """
        assert _body(message(type=kind, body="the transcript nobody asked to publish")) == expected

    def test_an_unknown_type_still_says_something(self) -> None:
        assert _body(message(type="something-new")) == "Sent an attachment"

    def test_a_long_message_is_cut(self) -> None:
        text = "x" * 500
        result = _body(message(body=text))
        assert len(result) == MAX_BODY_CHARS
        assert result.endswith("…")

    def test_a_message_at_the_limit_is_left_alone(self) -> None:
        """Off-by-one the other way would put an ellipsis on a complete
        sentence that fit."""
        text = "x" * MAX_BODY_CHARS
        assert _body(message(body=text)) == text


def test_the_task_is_registered_with_the_worker() -> None:
    """Queued by name from the API, so a missing registration is a job that
    is enqueued, never run, and never reported as failed."""
    assert "push_message" in {fn.__name__ for fn in WorkerSettings.functions}

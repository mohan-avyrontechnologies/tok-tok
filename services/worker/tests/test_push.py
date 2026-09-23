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

from toktok.config import Settings
from toktok.core.errors import ProviderError
from toktok.providers.registry import reset_provider_cache
from toktok_worker.main import WorkerSettings, startup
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


class TestStartupResolvesThePushProvider:
    """A misconfigured driver must stop the worker, not the reminders.

    The sweep resolves the provider *after* marking a batch as fired — that
    ordering is deliberate, so a slow vendor cannot hold row locks. It means a
    driver that raises on construction would consume reminders and then die
    before either the socket event or the push went out: once a minute,
    silently, with the rows already recorded as delivered.

    Building it during startup converts that into a worker that does not come
    up. These two tests are the only thing holding that ordering in place.
    """

    @pytest.fixture(autouse=True)
    def _hermetic(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Keep startup away from the database and the log configuration."""
        monkeypatch.setattr("toktok_worker.main.init_engine", lambda settings: None)
        monkeypatch.setattr("toktok_worker.main.configure_logging", lambda settings: None)
        reset_provider_cache()

    def _with(self, monkeypatch: pytest.MonkeyPatch, **overrides: Any) -> None:
        settings = Settings(**overrides)
        monkeypatch.setattr("toktok_worker.main.get_settings", lambda: settings)
        monkeypatch.setattr("toktok.providers.registry.get_settings", lambda: settings)

    async def test_refuses_to_start_with_a_driver_and_no_key(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._with(monkeypatch, push_driver="firebase")

        with pytest.raises(ProviderError, match="TOKTOK_FIREBASE_CREDENTIALS"):
            await startup({})

        reset_provider_cache()

    async def test_starts_with_the_stub(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The keyless default still has to boot."""
        self._with(monkeypatch, push_driver="stub")

        ctx: dict[str, Any] = {}
        await startup(ctx)

        assert ctx["settings"].push_driver == "stub"
        reset_provider_cache()

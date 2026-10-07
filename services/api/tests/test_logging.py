"""Log output that can carry the characters we log.

One narrow failure, and it was expensive out of proportion to its size. Windows
hands a process a cp1252 console; arq formats its own completed-job lines with
`←` and `●`. Neither character fits, so `logging` raised `UnicodeEncodeError`
while *handling a record*, printed thirty lines about it, and did that once per
job — twice a minute, forever. The local log became unreadable, which is the
state in which a real error goes unnoticed.

Telugu and Devanagari matter here for the same reason and are the product's
whole point: a log line naming a language is no use if writing it raises.
"""

from __future__ import annotations

import io
import logging
import sys
from typing import Any

import pytest

from toktok.config import Settings
from toktok.logging import _ensure_utf8_output, configure_logging, get_logger

# The two arq uses, plus a sample of each launch script.
AWKWARD = "← ● తెలుగు हिन्दी"


def local() -> Settings:
    return Settings(_env_file=None, env="local")


class TestStreamEncoding:
    def test_a_legacy_codepage_stream_is_reconfigured(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        monkeypatch.setattr(sys, "stdout", stream)
        monkeypatch.setattr(sys, "stderr", stream)

        assert stream.encoding == "cp1252"
        _ensure_utf8_output()
        assert stream.encoding == "utf-8"

    def test_a_utf8_stream_is_left_alone(self, monkeypatch: pytest.MonkeyPatch) -> None:
        stream = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        monkeypatch.setattr(sys, "stdout", stream)
        _ensure_utf8_output()
        assert stream.encoding == "utf-8"

    def test_both_streams_are_covered(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A traceback goes to stderr, so stderr has to be able to carry it."""
        out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        err = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        monkeypatch.setattr(sys, "stdout", out)
        monkeypatch.setattr(sys, "stderr", err)
        _ensure_utf8_output()
        assert (out.encoding, err.encoding) == ("utf-8", "utf-8")


class TestItNeverGetsInTheWay:
    """Configuring a log line must not be a reason not to start."""

    def test_a_stream_that_cannot_be_reconfigured_is_accepted(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """pytest's own capture replaces the streams with objects like this."""

        class NoReconfigure:
            encoding = "cp1252"

            def write(self, text: str) -> int:
                return len(text)

            def flush(self) -> None:
                return None

        monkeypatch.setattr(sys, "stdout", NoReconfigure())
        monkeypatch.setattr(sys, "stderr", NoReconfigure())
        _ensure_utf8_output()  # must not raise

    @pytest.mark.parametrize("failure", [ValueError("detached"), OSError("closed")])
    def test_a_stream_that_refuses_is_accepted(
        self, monkeypatch: pytest.MonkeyPatch, failure: Exception
    ) -> None:
        class Refuses:
            encoding = "cp1252"

            def reconfigure(self, **kwargs: Any) -> None:
                raise failure

        monkeypatch.setattr(sys, "stdout", Refuses())
        monkeypatch.setattr(sys, "stderr", Refuses())
        _ensure_utf8_output()  # must not raise


class TestTheLineThatUsedToBlowUp:
    def test_arq_job_lines_and_indic_text_log_without_raising(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The regression, end to end: arrows, bullets, Telugu and Devanagari.

        Asserted through `logging` rather than by writing to the stream
        directly, because the original failure happened inside a handler — and
        `logging` swallows handler errors into a traceback on stderr rather
        than raising, which is exactly why this went unnoticed for so long.
        """
        raised: list[BaseException] = []

        class Loud(logging.Handler):
            """Records what the real handler would have hidden."""

            def __init__(self, stream: Any) -> None:
                super().__init__()
                self.stream = stream

            def emit(self, record: logging.LogRecord) -> None:
                try:
                    self.stream.write(self.format(record) + "\n")
                except BaseException as exc:
                    raised.append(exc)

        stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        monkeypatch.setattr(sys, "stdout", stream)
        monkeypatch.setattr(sys, "stderr", stream)

        configure_logging(local())

        root = logging.getLogger()
        monkeypatch.setattr(root, "handlers", [Loud(stream)])
        get_logger("probe").info("arq.job_done", ref=f"cron:sweep {AWKWARD}")

        assert raised == [], f"logging raised {raised!r}"

    def test_the_characters_survive_the_round_trip(self, monkeypatch: pytest.MonkeyPatch) -> None:
        buffer = io.BytesIO()
        stream = io.TextIOWrapper(buffer, encoding="cp1252")
        monkeypatch.setattr(sys, "stdout", stream)
        monkeypatch.setattr(sys, "stderr", stream)

        _ensure_utf8_output()
        stream.write(AWKWARD)
        stream.flush()

        assert AWKWARD in buffer.getvalue().decode("utf-8")

    def test_configure_logging_reconfigures_before_it_logs(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Order matters: a basicConfig that captured the old stream would
        leave the handler on cp1252 whatever the stream later says."""
        stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        monkeypatch.setattr(sys, "stdout", stream)
        monkeypatch.setattr(sys, "stderr", stream)

        configure_logging(local())
        assert sys.stdout.encoding == "utf-8"

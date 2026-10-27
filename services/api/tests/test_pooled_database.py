"""Talking to a transaction pooler without preparing statements.

The database URL moved from Neon's direct endpoint to its pooler, which is
PgBouncer in *transaction* mode: a connection is handed to a different
client between transactions.

SQLAlchemy's asyncpg dialect prepares every statement and caches the
prepared objects per connection — a hundred of them by default, and its own
documentation calls it a 10% win. Against a pooler it is a bug: the
statement is prepared on one backend, the next transaction lands on
another, and the query fails with

    prepared statement "__asyncpg_stmt_1__" does not exist

intermittently, under load, and never on a developer's machine, which talks
to Postgres directly.

Two caches, two switches. Turning off only SQLAlchemy's leaves asyncpg
still preparing underneath it.

These are cheap tests for an expensive, intermittent, production-only
failure — and for one spelling mistake that is easy to make: the setting is
a *DBAPI* argument, so it belongs in `connect_args`. Passed to
`create_async_engine` directly it raises `TypeError: Invalid argument(s)`,
which at least fails loudly; passed nowhere it fails quietly in Singapore.
"""

from __future__ import annotations

from typing import Any

import pytest

import toktok.db.session as session
from toktok.config import Settings

POOLER = "postgresql+asyncpg://u:p@ep-x-pooler.ap-southeast-1.aws.neon.tech/db"
DIRECT = "postgresql+asyncpg://u:p@ep-x.ap-southeast-1.aws.neon.tech/db"
LOCAL = "postgresql+asyncpg://toktok:toktok@localhost:5432/toktok"


def _connect_args(url: str, monkeypatch: pytest.MonkeyPatch) -> dict[str, object] | None:
    captured: list[dict[str, object] | None] = []
    # Through the module attribute, which is what `monkeypatch.setattr`
    # below replaces. Imported directly it would be a different object, and
    # the spy would end up calling the real one it had just replaced.
    real = session.create_async_engine

    def spy(target: str, **kwargs: Any) -> object:
        connect_args = kwargs.get("connect_args")
        assert connect_args is None or isinstance(connect_args, dict)
        captured.append(connect_args)
        return real(target, **kwargs)

    monkeypatch.setattr(session, "create_async_engine", spy)
    monkeypatch.setattr(session, "_engine", None)
    session.init_engine(Settings(_env_file=None, database_url=url))
    monkeypatch.setattr(session, "_engine", None)
    return captured[-1]


class TestAgainstAPooler:
    def test_both_statement_caches_are_turned_off(self, monkeypatch: pytest.MonkeyPatch) -> None:
        args = _connect_args(POOLER, monkeypatch)
        assert args == {"prepared_statement_cache_size": 0, "statement_cache_size": 0}

    def test_the_pooler_is_recognised_by_its_hostname(self) -> None:
        # Neon spells it in the host. Nothing else distinguishes the two
        # endpoints, and the password and database name are identical.
        assert session._pooled(POOLER)
        assert not session._pooled(DIRECT)


class TestAgainstARealBackend:
    @pytest.mark.parametrize("url", [DIRECT, LOCAL])
    def test_the_caches_are_left_alone(self, url: str, monkeypatch: pytest.MonkeyPatch) -> None:
        # The caching is a genuine optimisation when the connection is ours
        # for the length of the session. Disabling it everywhere to be safe
        # would pay for the pooler's constraint on every developer machine
        # and on any deployment that talks to Postgres directly.
        assert _connect_args(url, monkeypatch) is None

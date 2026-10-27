"""Async engine and session lifecycle.

The engine is created once at application startup and shared. The worker
imports the same helpers, so API and worker connect identically.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)

# Re-exported deliberately, in the `as` spelling that says so.
#
# `test_pooled_database` replaces this name *on this module* to see what
# `init_engine` passes to it, so it is part of the module's interface rather
# than a private import — rename it and that test silently spies on nothing.
from sqlalchemy.ext.asyncio import create_async_engine as create_async_engine

from toktok.config import Settings

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def _pooled(url: str) -> bool:
    """Whether this URL points at a transaction pooler rather than Postgres.

    Neon spells it in the hostname — `…-pooler.…` — and the distinction is
    not cosmetic. The pooler is PgBouncer in *transaction* mode, where a
    connection is handed to a different client between transactions.

    asyncpg prepares statements and caches them per connection, which is a
    good optimisation against a real backend and a bug against a pooler: the
    statement is prepared on one server, the next transaction lands on
    another, and the query fails with `prepared statement "__asyncpg_stmt_1__"
    does not exist`. Intermittently, under load, and never on a developer's
    machine — which talks to Postgres directly.
    """
    return "-pooler." in url


def init_engine(settings: Settings) -> AsyncEngine:
    global _engine, _session_factory
    if _engine is None:
        # Caching prepared statements is only safe when the connection is
        # ours for the length of the session. Through a transaction pooler
        # it is not, so both layers that cache are turned off: SQLAlchemy's
        # asyncpg dialect keeps its own cache, and asyncpg keeps another.
        pooled = _pooled(settings.database_url)
        _engine = create_async_engine(
            settings.database_url,
            echo=settings.db_echo,
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            pool_pre_ping=True,
            **(
                {
                    "connect_args": {
                        # SQLAlchemy's asyncpg dialect prepares every
                        # statement and caches the prepared objects per
                        # connection, 100 of them by default. Its own
                        # documentation calls this a DBAPI argument rather
                        # than a dialect one, which is why it goes here and
                        # not beside `pool_size` — passed there it is
                        # rejected outright, which is at least a loud
                        # failure.
                        "prepared_statement_cache_size": 0,
                        # And asyncpg's own cache underneath it. Two layers,
                        # two switches; turning off only the first leaves
                        # the driver still preparing.
                        "statement_cache_size": 0,
                    }
                }
                if pooled
                else {}
            ),
        )
        _session_factory = async_sessionmaker(_engine, expire_on_commit=False, autoflush=False)
    return _engine


async def dispose_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    if _session_factory is None:
        raise RuntimeError("Database engine not initialised. Call init_engine() first.")
    return _session_factory


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """Transactional scope: commit on success, roll back on any exception.

    Used by the worker and by anything outside a request. Request handlers
    get the same behaviour through the ``Session`` dependency.
    """
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise

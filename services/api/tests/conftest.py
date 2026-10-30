"""Shared fixtures.

The unit suite runs with no infrastructure at all. Tests that genuinely need
Postgres or Redis are marked ``integration`` and skipped unless the
docker-compose stack is up, so a contributor with no Docker can still run the
default suite.
"""

from __future__ import annotations

import os

# Pin every external AI driver to its stub *before* anything imports the
# settings, which are cached and read `.env` on first construction.
#
# Without this the suite inherits whatever the developer has configured — and
# a machine with TOKTOK_ASR_DRIVER=sarvam runs the tests against the real
# vendor: slow, flaky, dependent on a network, and spending the owner's API
# credits every time anyone types `pytest`. Tests that want to observe a real
# adapter inject a fake one directly.
os.environ["TOKTOK_ASR_DRIVER"] = "stub"
os.environ["TOKTOK_LLM_DRIVER"] = "stub"
os.environ["TOKTOK_TTS_DRIVER"] = "stub"
os.environ["TOKTOK_TRANSLATION_DRIVER"] = "stub"


import asyncio
import datetime as dt
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from toktok.config import Settings, get_settings
from toktok.db.session import dispose_engine, init_engine, session_scope
from toktok.main import create_app, sio
from toktok.modules.health.router import WORKER_HEALTH_KEY
from toktok.providers.registry import reset_provider_cache


def _redirect_to_a_test_database() -> str:
    """Point the suite at its own database, and say so in the environment.

    This suite empties every table before each test. Until this existed it
    did that to whatever ``TOKTOK_DATABASE_URL`` pointed at — which for every
    developer is the database they are actually using. Running ``pytest``
    therefore deleted their accounts, conversations and reminders, and the
    symptom was data that "stopped saving": register, work, run the tests,
    and the account is gone.

    The name is derived rather than configured so it tracks whatever the
    developer set up: ``toktok`` becomes ``toktok_test`` on the same server,
    with the same credentials. ``TOKTOK_TEST_DATABASE_URL`` overrides it for
    anyone who wants the test database somewhere else entirely.

    Set through ``os.environ`` because that outranks ``.env`` in
    pydantic-settings, so it wins no matter what the file says.
    """
    override = os.environ.get("TOKTOK_TEST_DATABASE_URL")
    url = override or str(Settings().database_url)

    if not override:
        split = urlsplit(url)
        name = split.path.lstrip("/") or "toktok"
        if not name.endswith("_test"):
            url = urlunsplit(split._replace(path=f"/{name}_test"))

    url = _per_worker(url)
    os.environ["TOKTOK_DATABASE_URL"] = url
    return url


def _worker_id() -> str | None:
    """Which parallel worker this process is, or None when running alone.

    xdist sets this in each worker's environment before conftest is imported,
    which is the only reason the split below can happen at import time.
    """
    worker = os.environ.get("PYTEST_XDIST_WORKER")
    return worker if worker and worker != "master" else None


def _per_worker(url: str) -> str:
    """One database per parallel worker, named so the guard still recognises it.

    The suite truncates every table before each test. Two workers sharing one
    database would therefore delete each other's rows mid-test, which is the
    exact failure this suite has already been bitten by twice — a 201 for a
    row that is not there afterwards, failing in a different place each run.
    So parallelism has to mean separate databases, not a shared one with
    careful tests.

    The worker id goes *before* the suffix — `toktok_gw0_test`, not
    `toktok_test_gw0` — because `_is_test_database` refuses to truncate
    anything whose name does not end in `_test`. Named the other way round
    every worker would stop on that guard, which is the guard working
    correctly and would look like the parallel run being broken.

    Each database is created and migrated on demand by `_test_database`
    below, so nothing has to be set up by hand.
    """
    worker = _worker_id()
    if worker is None:
        return url
    split = urlsplit(url)
    name = split.path.lstrip("/")
    base = name.removesuffix("_test")
    return urlunsplit(split._replace(path=f"/{base}_{worker}_test"))


def _isolate_redis_for_this_worker() -> None:
    """A Redis database index of this worker's own.

    Redis holds rate-limit counters, the worker heartbeat and the socket.io
    backplane, and `clean_state` deletes all three between tests. Shared
    across workers that is the same cross-deletion problem as the Postgres
    one: one worker clearing `ratelimit:*` mid-test hands another worker a
    fresh allowance halfway through the test that was proving the limit
    works.

    Numbered databases rather than key prefixes because the code under test
    builds its own keys and must not have to know it is being tested. Redis
    ships with sixteen, index 0 is left to whatever the developer is running,
    so fifteen workers is the ceiling — far above the `cpu_count - 2` that
    `-n auto` actually asks for.
    """
    worker = _worker_id()
    if worker is None:
        return
    index = int(worker.removeprefix("gw")) + 1
    if index > 15:
        raise RuntimeError(
            f"{worker} has no Redis database to itself: Redis has sixteen and "
            "index 0 is left for development. Run with at most -n 15."
        )
    split = urlsplit(os.environ.get("TOKTOK_REDIS_URL") or str(Settings().redis_url))
    os.environ["TOKTOK_REDIS_URL"] = urlunsplit(split._replace(path=f"/{index}"))


TEST_DATABASE_URL = _redirect_to_a_test_database()
_isolate_redis_for_this_worker()

# Anything that read the settings while this module was being imported saw the
# developer's database. Nothing should have, but clearing costs nothing and
# the alternative is a suite that silently truncates the wrong one.
get_settings.cache_clear()

# Every table the identity surface can touch. Truncating is faster than
# recreating the schema and keeps the pgvector and trigram indexes in place.
TRUNCATE_SQL = text(
    "TRUNCATE TABLE refresh_tokens, password_resets, profiles, contacts, "
    "call_record_optouts, conversation_members, "
    "conversation_invites, message_translations, "
    "voice_notes, attachments, messages, conversations, "
    "document_chunks, documents, ai_routings, reminders, devices, audit_log, users "
    "RESTART IDENTITY CASCADE"
)


@pytest.fixture(scope="session")
def settings() -> Settings:
    return get_settings()


@pytest.fixture(autouse=True)
def _clear_provider_cache() -> Iterator[None]:
    reset_provider_cache()
    yield
    reset_provider_cache()


def _infra_available() -> bool:
    return os.environ.get("TOKTOK_TEST_INFRA", "0") == "1"


def requires_infra() -> None:
    if not _infra_available():
        pytest.skip("set TOKTOK_TEST_INFRA=1 with docker-compose running")


def _is_test_database(url: str) -> bool:
    """True only for a database whose name ends in ``_test``."""
    return urlsplit(url).path.lstrip("/").endswith("_test")


async def _create_test_database() -> None:
    """Create the test database and its extensions if they are not there.

    ``infra/postgres-init.sql`` installs pgvector and pg_trgm into the
    database the container creates on first boot, which is the development
    one. A second database on the same server starts without them, and the
    schema needs both — so they are installed here rather than left to fail
    halfway through a migration.
    """
    split = urlsplit(TEST_DATABASE_URL)
    name = split.path.lstrip("/")

    # AUTOCOMMIT because CREATE DATABASE cannot run inside a transaction, and
    # against `postgres` because it cannot run inside the database being
    # created either.
    admin = create_async_engine(
        urlunsplit(split._replace(path="/postgres")), isolation_level="AUTOCOMMIT"
    )
    try:
        async with admin.connect() as connection:
            found = await connection.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": name}
            )
            if not found:
                # The name comes from configuration, not from user input, and
                # is quoted so an unusual one cannot break the statement.
                await connection.execute(text(f'CREATE DATABASE "{name}"'))
    finally:
        await admin.dispose()

    engine = create_async_engine(TEST_DATABASE_URL, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            await connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            await connection.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
    finally:
        await engine.dispose()


def _migrate_test_database() -> None:
    """Bring the test database up to head.

    Migrations rather than ``create_all``: it is the same path production
    takes, so a broken revision fails here instead of on deploy.
    """
    from alembic import command
    from alembic.config import Config

    root = Path(__file__).resolve().parents[3]
    config = Config(str(root / "alembic.ini"))
    # Absolute, because alembic.ini states these relative to the repository
    # root and pytest may be invoked from anywhere.
    config.set_main_option("script_location", str(root / "infra" / "alembic"))
    # env.py reads the URL from the settings, which now name the test
    # database, so there is nothing to pass here.
    command.upgrade(config, "head")


@pytest.fixture(scope="session", autouse=True)
def _test_database() -> Iterator[None]:
    """Make sure the suite's own database exists before anything runs."""
    if not _infra_available():
        yield
        return

    asyncio.run(_create_test_database())
    _migrate_test_database()
    yield


async def _truncate_everything(cfg: Settings) -> None:
    """Empty every table, and get past a lock somebody left behind.

    `TRUNCATE` takes an `AccessExclusiveLock` on each table it names. The
    engine is a module global whose pool outlives a test, so a connection
    checked back in while still inside a transaction keeps its
    `RowExclusiveLock` — and this truncate deadlocks against it:

        DeadlockDetectedError: deadlock detected
        Process A waits for AccessExclusiveLock on relation X
        Process B waits for RowExclusiveLock on relation Y

    That was the flakiness. It presented as timeouts and dropped connections,
    in a different test every run, each one passing when re-run on its own —
    because whether the lock was still held depended on timing.

    The cure is to throw away the pool, since the holder is a connection in
    it. Done unconditionally — which is where this started — it costs a new
    pool and a new TCP connection per test, and the suite went from nine
    minutes to seven seconds *per test*. So it is done on failure instead:
    the common case pays one statement, and the rare case pays a dispose and
    a retry. Both end with an empty database, which is the only thing the
    test after this cares about.

    `lock_timeout` is there for the other shape of the same problem. A
    deadlock is detected at once and raises; a connection merely sitting idle
    in a transaction is not a cycle, so the truncate would wait for it for
    ever. Five seconds is long enough that no honest truncate hits it.
    """
    # The engine, for the first test of the run. `session_scope` reads a
    # module global that the app's lifespan sets, and this fixture runs
    # before any app exists. Idempotent, so every test after the first keeps
    # the pool it already has — which is the whole point of the shape below.
    init_engine(cfg)

    try:
        async with session_scope() as db:
            await db.execute(text("SET lock_timeout = '5s'"))
            await db.execute(TRUNCATE_SQL)
        return
    except DBAPIError as exc:
        log_line = f"truncate blocked ({type(exc.orig).__name__}); dropping the pool"
        print(log_line, flush=True)

    # The pool is where the lock holder is, so it goes. Rebuilt immediately:
    # `session_scope` reads a module global, and leaving it disposed would
    # fail every test from here on rather than only this one.
    await dispose_engine()
    init_engine(cfg)
    async with session_scope() as db:
        await db.execute(TRUNCATE_SQL)


@pytest.fixture
async def clean_state() -> AsyncIterator[None]:
    """Empty database and cleared rate-limit counters before each test.

    Rate limits are keyed by client address, and every test shares one, so
    without clearing them the eleventh login test would fail for the wrong
    reason.
    """
    requires_infra()
    cfg = get_settings()

    # The guard that makes the accident above impossible to repeat. Emptying
    # every table is only ever acceptable against a database that exists for
    # that purpose, so anything not named `*_test` stops the run outright
    # rather than deleting somebody's work.
    if not _is_test_database(cfg.database_url):
        pytest.fail(
            "Refusing to truncate "
            f"{urlsplit(cfg.database_url).path.lstrip('/')!r}: it is not a test "
            "database. The suite empties every table, so it only ever runs "
            "against a database whose name ends in '_test'.",
            pytrace=False,
        )

    await _truncate_everything(cfg)

    redis: Redis = Redis.from_url(cfg.redis_url, decode_responses=True)
    keys = [key async for key in redis.scan_iter("ratelimit:*")]
    if keys:
        await redis.delete(*keys)
    # And the worker heartbeat, for the same reason the rate limits go: it is
    # state one test leaves behind that changes what the next one sees.
    # `/ready` reports a `worker` check now, read from this key, and anything
    # that drained a queue leaves it set for thirty seconds — long enough to
    # reach the next test and tell it a worker is running when none is.
    await redis.delete(WORKER_HEALTH_KEY)
    await redis.aclose()

    yield


@pytest.fixture
async def worker_ctx(clean_state: None) -> AsyncIterator[dict[str, object]]:
    """The context arq hands a task, with the Redis handle it really gets.

    The reminder sweep reads ``ctx["redis"]`` to check who is connected before
    it pushes. Tests were calling it with ``{}``, which meant every one of them
    raised `KeyError: 'redis'` the moment a reminder was actually dispatched —
    so the firing tests only ever passed while the sweep found nothing to do,
    and the whole delivery half went unexercised.
    """
    cfg = get_settings()
    redis: Redis = Redis.from_url(cfg.redis_url, decode_responses=True)
    try:
        yield {"redis": redis}
    finally:
        await redis.aclose()


@pytest.fixture
async def client(clean_state: None) -> AsyncIterator[AsyncClient]:
    """An HTTP client bound to the app in-process, with its own cookie jar.

    ``LifespanManager`` runs startup and shutdown so the database engine and
    Redis client exist, exactly as they would in production.

    With one deliberate difference: no embedded worker. Tests that need a job
    to have run call the task directly, which is both faster and the only way
    to assert on its result — a queue consumer racing the assertions would
    make them flaky and prove nothing about the job either way.

    Honoured whatever `TOKTOK_RUN_WORKER_IN_API` says, so a developer whose
    `.env` turns the worker on for local use does not thereby start one inside
    every test.
    """
    settings = get_settings().model_copy(update={"run_worker_in_api": False})
    app = create_app(settings=settings, sio=sio)
    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as http:
            yield http


@pytest.fixture
async def second_device(client: AsyncClient) -> AsyncIterator[AsyncClient]:
    """A separate client sharing the app but not the cookie jar.

    This is what "signs in on a second device" actually means: a different
    browser with no knowledge of the first one's session.

    Built with the same settings override as `client`, and that is not a
    detail. Without it this app honoured `TOKTOK_RUN_WORKER_IN_API`, which is
    `true` in a normal development `.env` — so every test that signed in on a
    second device started a real arq worker inside the test process. It polled
    Redis, picked up whatever job the suite had enqueued, and opened its own
    session; when the test ended the task was cancelled mid-transaction and
    the connection sat `idle in transaction` holding locks. The next test's
    `TRUNCATE` then blocked on it, which deadlocks the run against itself, and
    in the luckier case the truncate landed *during* the following test and
    deleted rows it had just written. The symptom was a `201` for a row that
    was not in the database afterwards: a suite that failed in a different
    place each time and never in the one that was wrong.
    """
    settings = get_settings().model_copy(update={"run_worker_in_api": False})
    app = create_app(settings=settings, sio=sio)
    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as http:
            yield http


# --- helpers ---------------------------------------------------------------


def a_zone_where_the_local_hour_is(hour: int, now: dt.datetime | None = None) -> str:
    """A timezone in which this instant reads as roughly ``hour`` o'clock.

    Returns a fixed-offset zone, so there is no daylight saving to reason
    about and the hour it names is the hour you get.
    """
    moment = now or dt.datetime.now(dt.UTC)
    offset = hour - moment.hour
    if offset > 12:
        offset -= 24
    if offset < -11:
        offset += 24
    # POSIX inverts the sign: `Etc/GMT+7` is seven hours *behind* UTC. Hence
    # the negation, which is the one thing here that reads wrong and is right.
    #
    # Callers must pass this through `params=` and never interpolate it into a
    # URL. Half of these names contain a `+`, which a query string decodes as
    # a space — so `?timezone=Etc/GMT+1` arrives as `Etc/GMT 1`, fails to
    # resolve, and the endpoint quietly falls back to the account's own zone.
    # That reads as the server ignoring the parameter, and it only happens for
    # the eleven hours of the day when the computed offset comes out positive,
    # which is how it got past a first run.
    return f"Etc/GMT{-offset:+d}"


def a_zone_where_it_is_midday(now: dt.datetime | None = None) -> str:
    """A timezone in which this instant is the middle of the afternoon.

    ## Why a test would want such a thing

    "Today" is a calendar day in somebody's own zone, and two tests assert
    that a reminder due in an hour lands in it. Both passed for twenty-three
    hours a day and failed in the last one: at 23:30 in Asia/Kolkata, an hour
    from now is tomorrow, so `today` is empty and the assertion is wrong about
    a server that is behaving perfectly.

    They failed for real during a suite run that happened to cross midnight,
    which is the worst way to meet a flaky test — in the middle of verifying
    something else, looking exactly like a regression. A test that lies once a
    day costs more than it protects.

    ## Why a zone rather than a frozen clock

    Freezing time would mean reaching into the service under test to replace
    its idea of now — across an HTTP boundary, for a value it reads from the
    standard library. Choosing the zone changes only what the *request* asks
    for, which is a parameter the endpoint already takes from every client,
    and leaves the server's own clock alone. These tests are about the split
    between today and later; they were never about Asia/Kolkata.
    """
    return a_zone_where_the_local_hour_is(12, now)


DEFAULT_PASSWORD = "a-perfectly-fine-passphrase"


async def register(
    http: AsyncClient,
    *,
    email: str = "abhilash@example.com",
    password: str = DEFAULT_PASSWORD,
    display_name: str = "Abhilash",
    platform: str = "web",
    **extra: Any,
) -> dict[str, Any]:
    response = await http.post(
        "/v1/auth/register",
        json={
            "email": email,
            "password": password,
            "display_name": display_name,
            "platform": platform,
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def auth_headers(session: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {session['access_token']}"}


async def open_direct(
    http: AsyncClient, session: dict[str, Any], other_user_id: str
) -> dict[str, Any]:
    response = await http.post(
        "/v1/conversations/direct",
        json={"user_id": other_user_id},
        headers=auth_headers(session),
    )
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


async def send(
    http: AsyncClient,
    session: dict[str, Any],
    conversation_id: str,
    body: str,
    **extra: Any,
) -> Any:
    return await http.post(
        f"/v1/conversations/{conversation_id}/messages",
        json={"body": body, **extra},
        headers=auth_headers(session),
    )

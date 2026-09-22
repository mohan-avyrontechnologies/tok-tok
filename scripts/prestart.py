"""Make an empty database ready to be migrated, then migrate it.

Two steps that have to happen in this order, and neither belongs inside the
application.

**Extensions.** The schema depends on `vector`, `pg_trgm` and `unaccent` —
embeddings, fuzzy recipient matching, and the transliteration pass that feeds
it. Locally these are created by `infra/postgres-init.sql`, which Postgres
runs once on first container boot. A managed database never runs that file,
so on a hosted deploy the extensions simply would not exist and the first
migration that references `vector` would fail with a type error naming
nothing useful. Creating them here puts them on the same path as the
migrations they are a prerequisite for.

**Migrations.** `alembic upgrade head` is idempotent, so running it on every
boot costs a round trip when there is nothing to do. It is deliberately not
run as a separate deploy step: those are a paid feature on some hosts, and a
schema that lags the code it is serving is a worse failure than a slow start.

The one caveat worth knowing: with several API instances booting at once,
they would race. Alembic takes a lock on its version table so the loser waits
rather than corrupting anything, but if this ever scales past a single
instance, move this to a release command.
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.engine.url import make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError
from sqlalchemy.ext.asyncio import create_async_engine

ROOT = Path(__file__).resolve().parent.parent

# The API and the worker both put `services/api` on the path; this script runs
# before either, so it does the same for itself.
sys.path.insert(0, str(ROOT / "services" / "api"))

from toktok.config import get_settings  # noqa: E402

# Named here rather than read from postgres-init.sql so this file stands
# alone; the two lists are checked against each other by a test.
EXTENSIONS = ("vector", "pg_trgm", "unaccent")


async def _create_extensions(url: str) -> None:
    """Over asyncpg, because that is the only driver installed.

    `infra/alembic/env.py` makes the same choice for the same reason: the
    migrations run on the same driver and URL as the application, so there is
    no second connection string to keep in step and no sync driver to carry
    in the image for one statement at boot.
    """
    engine = create_async_engine(url, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            for extension in EXTENSIONS:
                # IF NOT EXISTS so a redeploy is a no-op, and so this works
                # against a database somebody has already prepared by hand.
                await connection.execute(sa.text(f"CREATE EXTENSION IF NOT EXISTS {extension}"))
                print(f"prestart: extension {extension} ready")  # noqa: T201
    finally:
        await engine.dispose()


def main() -> int:
    # Read through `Settings` rather than from the environment directly.
    #
    # That is the whole point: `Settings` is where a pasted connection string
    # gets its driver prefix and loses the libpq parameters asyncpg cannot
    # read. Reaching past it for the raw value — which this script used to do
    # — meant the application understood a URL that this script did not, and
    # the deploy died here with SQLAlchemy's parser error rather than
    # anywhere useful. One normalisation, one code path.
    settings = get_settings()

    try:
        asyncio.run(_create_extensions(settings.database_url))
    except ArgumentError:
        # Never print the URL: it carries the password. The shape is enough
        # to tell somebody what to look at.
        raw = settings.database_url
        for line in (
            "prestart: TOKTOK_DATABASE_URL is not a database URL.",
            # Never the whole value: it carries the password. The first few
            # characters are enough to show what went wrong.
            f"  It starts with: {raw[:12]!r}",
            "  Expected a bare URL beginning 'postgresql://'.",
            "  Neon's psql tab hands you a whole shell command — copy the",
            "  connection string itself, without the 'psql' or the quotes.",
        ):
            print(line, file=sys.stderr)  # noqa: T201
        return 1
    except (OSError, SQLAlchemyError) as error:
        # A URL that parsed but did not connect. The useful thing to say is
        # *where* it tried to go — a hostname that does not resolve looks
        # identical to one that is simply down until you can see it, and the
        # traceback buries it sixty frames deep inside asyncpg.
        #
        # Host, port and database only. The username and password live in the
        # same URL and are not anybody's business in a build log.
        target = make_url(settings.database_url)
        for line in (
            "prestart: could not reach the database.",
            # `repr`, so a stray newline or trailing space from a wrapped
            # paste is shown as an escape rather than as nothing at all.
            f"  host:     {target.host!r}",
            f"  port:     {target.port or 5432}",
            f"  database: {target.database!r}",
            f"  {type(error).__name__}: {error}",
            "",
            "  'Name or service not known' means DNS has never heard of that",
            "  host, so it is the address that is wrong rather than the",
            "  database that is down. A Neon host looks like",
            "  ep-something-12345678.<region>.aws.neon.tech — check none of it",
            "  was lost when the string was copied.",
        ):
            print(line, file=sys.stderr)  # noqa: T201
        return 1

    print("prestart: running migrations")  # noqa: T201
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT,
        check=False,
    )
    if result.returncode != 0:
        print("prestart: migrations failed", file=sys.stderr)  # noqa: T201
        return result.returncode

    print("prestart: database is up to date")  # noqa: T201
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

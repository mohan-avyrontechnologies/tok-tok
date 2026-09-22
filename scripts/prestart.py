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
import os
import subprocess
import sys
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

ROOT = Path(__file__).resolve().parent.parent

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
    url = os.environ.get("TOKTOK_DATABASE_URL")
    if not url:
        print("prestart: TOKTOK_DATABASE_URL is not set", file=sys.stderr)  # noqa: T201
        return 1

    asyncio.run(_create_extensions(url))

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

"""Configuration parsing and the shared-environment guard."""

from __future__ import annotations

import re
from typing import Any

import pytest
from pydantic import ValidationError

from toktok.config import DEV_JWT_SECRET, Settings
from toktok.realtime.server import realtime_allowed_origins

GOOD_SECRET = "a" * 48


def build(**overrides: Any) -> Settings:
    # _env_file=None so a developer's local .env cannot change the result.
    return Settings(_env_file=None, **overrides)


class TestListParsing:
    def test_accepts_comma_separated(self) -> None:
        settings = build(cors_origins="http://a.test, http://b.test")
        assert settings.cors_origins == ["http://a.test", "http://b.test"]

    def test_accepts_json_array(self) -> None:
        settings = build(supported_languages='["en-IN", "ta-IN"]')
        assert settings.supported_languages == ["en-IN", "ta-IN"]

    def test_accepts_a_real_list(self) -> None:
        assert build(cors_origins=["http://c.test"]).cors_origins == ["http://c.test"]


class TestSharedEnvironmentGuard:
    def test_local_tolerates_the_dev_secret(self) -> None:
        """Local development must stay zero-configuration."""
        assert build(env="local").jwt_secret == DEV_JWT_SECRET

    @pytest.mark.parametrize("env", ["staging", "production"])
    def test_rejects_the_dev_secret(self, env: str) -> None:
        with pytest.raises(ValidationError, match="development placeholder"):
            build(env=env)

    def test_rejects_a_short_secret(self) -> None:
        with pytest.raises(ValidationError, match="at least 32"):
            build(env="production", jwt_secret="too-short")

    def test_rejects_debug(self) -> None:
        with pytest.raises(ValidationError, match="TOKTOK_DEBUG"):
            build(env="production", jwt_secret=GOOD_SECRET, debug=True)

    def test_accepts_a_properly_configured_production(self) -> None:
        settings = build(env="production", jwt_secret=GOOD_SECRET)
        assert settings.is_production
        assert settings.debug is False


class TestCorsOrigins:
    """Local development must not break when Next.js moves ports.

    When 3000 is busy Next silently starts on 3001, and a strict allowlist
    then rejects every request from it — which the browser reports as a bare
    "ERR_FAILED" with no mention of CORS. Locally that is a papercut for no
    security gain; in production the origin is a real boundary.
    """

    def test_local_accepts_any_localhost_port(self) -> None:
        pattern = build(env="local").cors_origin_regex
        assert pattern is not None

        matcher = re.compile(pattern)
        for origin in (
            "http://localhost:3000",
            "http://localhost:3002",
            "http://127.0.0.1:8080",
        ):
            assert matcher.fullmatch(origin), origin

    def test_local_still_rejects_other_hosts(self) -> None:
        matcher = re.compile(build(env="local").cors_origin_regex or "")
        for origin in (
            "http://evil.example",
            "https://localhost.evil.example",
            "http://notlocalhost:3000",
        ):
            assert not matcher.fullmatch(origin), origin

    @pytest.mark.parametrize("env", ["staging", "production"])
    def test_production_has_no_wildcard(self, env: str) -> None:
        settings = build(env=env, jwt_secret=GOOD_SECRET)
        assert settings.cors_origin_regex is None


class TestRealtimeOrigins:
    """Socket.IO keeps its own allowlist, separate from the REST middleware.

    It used to mirror the REST policy — any origin locally, the strict list in
    production — and that is exactly what locked the phone out of realtime.
    React Native sets ``Origin`` to the origin of the URL it connects to, the
    API's own, which is the one value a list of *web* origins never contains.
    The handshake was refused with a 403 before authentication ran, so REST
    kept working, the chat list loaded, and the socket said "Offline" forever
    with nothing but a log line to show for it.

    The failure this class now guards against is the fix being undone by
    somebody tidying the two policies back into agreement.
    """

    @pytest.mark.parametrize("env", ["local", "staging", "production"])
    def test_every_environment_accepts_any_origin(self, env: str) -> None:
        settings = build(env=env, jwt_secret=GOOD_SECRET, cors_origins="https://toktok.example")
        assert realtime_allowed_origins(settings) == "*"

    def test_the_strict_rest_list_does_not_leak_into_realtime(self) -> None:
        """The two policies are deliberately different, not accidentally so.

        REST is protected by an origin because a browser attaches its cookies
        by itself. The socket carries a JWT the client sets by hand, which a
        page on another origin can neither read nor cause to be sent — so the
        origin protects nothing here, and enforcing it only excludes clients
        that have no origin to give.
        """
        settings = build(
            env="production", jwt_secret=GOOD_SECRET, cors_origins="https://toktok.example"
        )

        assert settings.cors_origins == ["https://toktok.example"]
        assert realtime_allowed_origins(settings) != settings.cors_origins


class TestDerivedValues:
    def test_alembic_url_drops_the_async_driver(self) -> None:
        settings = build(database_url="postgresql+asyncpg://u:p@h:5432/db")
        assert settings.sync_database_url == "postgresql://u:p@h:5432/db"


class TestDeploymentPrerequisites:
    """What a hosted database needs before a migration can run.

    Locally the extensions arrive via `infra/postgres-init.sql`, which
    Postgres runs once on first container boot. A managed database never runs
    that file, so `scripts/prestart.py` creates them instead. Two lists of the
    same three names, in two places, is exactly the pair that drifts — one
    gets a fourth extension and the other finds out in production.
    """

    def test_prestart_creates_every_extension_the_local_stack_does(self) -> None:
        import importlib.util
        from pathlib import Path

        root = Path(__file__).resolve().parents[3]
        init_sql = (root / "infra" / "postgres-init.sql").read_text(encoding="utf-8")

        # Loaded by path rather than imported: `scripts/` is a directory of
        # entry points, not a package, and putting it on `sys.path` for one
        # constant would make it importable from everywhere else too.
        spec = importlib.util.spec_from_file_location("prestart", root / "scripts" / "prestart.py")
        assert spec and spec.loader
        prestart = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(prestart)

        declared = {
            line.split("EXISTS")[1].strip().rstrip(";")
            for line in init_sql.splitlines()
            if "CREATE EXTENSION" in line
        }

        assert declared, "postgres-init.sql stopped declaring extensions"
        assert set(prestart.EXTENSIONS) == declared, (
            "prestart.py and postgres-init.sql disagree about which extensions "
            "the schema needs, so a deploy will differ from a local stack"
        )


class TestPastedConnectionStrings:
    """The URL a hosting provider gives you should just work.

    Neon, Supabase, Heroku and Render all hand out libpq-flavoured URLs, and
    none of them is directly usable here: the bare scheme resolves to
    psycopg2, which is not installed, and asyncpg rejects `sslmode` and
    `channel_binding` because it spells that setting `ssl`. Requiring three
    silent hand-edits before pasting is how a deploy fails on a missing
    psycopg2 and nobody can see why.
    """

    def test_a_neon_url_survives_being_pasted_verbatim(self) -> None:
        settings = Settings(
            database_url=(
                "postgresql://toktok:pw@ep-cool-sun.ap-southeast-1.aws.neon.tech/toktok"
                "?sslmode=require&channel_binding=require"
            )
        )

        assert settings.database_url.startswith("postgresql+asyncpg://")
        assert "sslmode" not in settings.database_url
        assert "channel_binding" not in settings.database_url
        # The database asked for TLS, so it still gets it — in asyncpg's spelling.
        assert "ssl=require" in settings.database_url

    def test_the_heroku_scheme_is_accepted_too(self) -> None:
        """`postgres://` is what several providers emit and SQLAlchemy refuses."""
        settings = Settings(database_url="postgres://u:p@host:5432/db")

        assert settings.database_url == "postgresql+asyncpg://u:p@host:5432/db"

    def test_a_local_url_is_left_exactly_alone(self) -> None:
        """No SSL was asked for, so none is invented."""
        url = "postgresql+asyncpg://toktok:toktok@localhost:5432/toktok"

        assert Settings(database_url=url).database_url == url

    def test_an_explicit_driver_is_respected(self) -> None:
        """`+psycopg` would be somebody's deliberate choice, not a mistake."""
        url = "postgresql+psycopg://u:p@host/db"

        assert Settings(database_url=url).database_url == url

    def test_sslmode_disable_does_not_become_ssl_require(self) -> None:
        """Rewriting that would be the opposite of what was asked for."""
        settings = Settings(database_url="postgresql://u:p@host/db?sslmode=disable")

        assert "ssl=" not in settings.database_url

    def test_unrelated_parameters_are_kept(self) -> None:
        settings = Settings(
            database_url="postgresql://u:p@host/db?sslmode=require&application_name=toktok"
        )

        assert "application_name=toktok" in settings.database_url

    def test_alembic_still_gets_a_synchronous_url(self) -> None:
        """`sync_database_url` strips the driver it just added."""
        settings = Settings(database_url="postgresql://u:p@host/db?sslmode=require")

        assert "+asyncpg" not in settings.sync_database_url

    def test_a_string_copied_from_neons_psql_tab_works(self) -> None:
        """The dashboard offers the same credentials under several tabs, and
        one of them hands you a whole shell command.

        Pasted into a field that wants a URL, that produced "Could not parse
        SQLAlchemy URL from given URL string" — a traceback naming
        SQLAlchemy's parser rather than the `psql '` on the front.
        """
        settings = Settings(
            database_url=(
                "psql 'postgresql://toktok:pw@ep-cool-sun.aws.neon.tech/toktok"
                "?sslmode=require&channel_binding=require'"
            )
        )

        assert settings.database_url.startswith("postgresql+asyncpg://")
        assert "psql" not in settings.database_url
        assert "'" not in settings.database_url
        assert "ssl=require" in settings.database_url

    @pytest.mark.parametrize("quote", ["'", '"'])
    def test_quotes_that_came_along_for_the_ride_are_dropped(self, quote: str) -> None:
        url = "postgresql://u:p@host/db"
        settings = Settings(database_url=f"{quote}{url}{quote}")

        assert settings.database_url == "postgresql+asyncpg://u:p@host/db"

    def test_every_accepted_shape_parses_as_a_url(self) -> None:
        """The property that actually matters: whatever was pasted, what
        comes out is something SQLAlchemy can build an engine from."""
        from sqlalchemy.engine.url import make_url

        pasted = [
            "postgresql://u:p@host/db?sslmode=require&channel_binding=require",
            "psql 'postgresql://u:p@host/db?sslmode=require'",
            "'postgresql://u:p@host/db'",
            '"postgresql://u:p@host/db"',
            "postgres://u:p@host/db",
            "postgresql+asyncpg://u:p@host/db",
        ]
        for raw in pasted:
            url = make_url(Settings(database_url=raw).database_url)
            assert url.drivername == "postgresql+asyncpg", raw

    def test_a_connection_string_that_wrapped_when_pasted_is_repaired(self) -> None:
        """The failure this exists for is invisible.

        A long URL wrapped across two lines in a terminal or a textarea takes
        the newline with it. `make_url` folds that into the hostname, DNS has
        never heard of the result, and the error prints a host that looks
        exactly right because a newline renders as nothing.
        """
        from sqlalchemy.engine.url import make_url

        newline = chr(10)
        wrapped = (
            "postgresql://u:p@ep-cool-sun-a1b2c3d4.ap-southeast-1.aws.n"
            + newline
            + "eon.tech/neondb?sslmode=require"
        )

        # What it does without help, i.e. the bug.
        assert "\n" in str(make_url(wrapped).host)

        host = make_url(Settings(database_url=wrapped).database_url).host
        assert host == "ep-cool-sun-a1b2c3d4.ap-southeast-1.aws.neon.tech"

    def test_trailing_whitespace_does_not_reach_the_hostname(self) -> None:
        url = "postgresql://u:p@ep-x.aws.neon.tech/neondb " + chr(10)

        from sqlalchemy.engine.url import make_url

        assert make_url(Settings(database_url=url).database_url).host == "ep-x.aws.neon.tech"

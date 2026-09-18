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

    Missing that is a nasty failure to debug: REST keeps working while
    realtime goes quietly offline, and the only evidence is one line in the
    server log. These assert the two policies agree.
    """

    def test_local_realtime_accepts_any_origin_like_rest_does(self) -> None:
        assert realtime_allowed_origins(build(env="local")) == "*"

    @pytest.mark.parametrize("env", ["staging", "production"])
    def test_production_realtime_uses_the_strict_list(self, env: str) -> None:
        settings = build(env=env, jwt_secret=GOOD_SECRET, cors_origins="https://toktok.example")
        assert realtime_allowed_origins(settings) == ["https://toktok.example"]


class TestDerivedValues:
    def test_alembic_url_drops_the_async_driver(self) -> None:
        settings = build(database_url="postgresql+asyncpg://u:p@h:5432/db")
        assert settings.sync_database_url == "postgresql://u:p@h:5432/db"

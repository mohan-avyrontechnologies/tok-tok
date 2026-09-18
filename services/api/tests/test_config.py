"""Configuration parsing and the shared-environment guard."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from toktok.config import DEV_JWT_SECRET, Settings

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


class TestDerivedValues:
    def test_alembic_url_drops_the_async_driver(self) -> None:
        settings = build(database_url="postgresql+asyncpg://u:p@h:5432/db")
        assert settings.sync_database_url == "postgresql://u:p@h:5432/db"

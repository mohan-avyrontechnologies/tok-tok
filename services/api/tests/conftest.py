"""Shared fixtures.

The unit suite runs with no infrastructure at all. Tests that genuinely need
Postgres or Redis are marked ``integration`` and skipped unless the
docker-compose stack is up, so a contributor with no Docker can still run the
default suite.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterator

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from toktok.config import Settings, get_settings
from toktok.main import create_app
from toktok.providers.registry import reset_provider_cache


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


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    """An HTTP client bound to the app in-process.

    ``LifespanManager`` runs startup and shutdown so the database engine and
    Redis client exist, exactly as they would in production.
    """
    if not _infra_available():
        pytest.skip("set TOKTOK_TEST_INFRA=1 with docker-compose running")

    app = create_app()
    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as http:
            yield http

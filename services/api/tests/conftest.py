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

from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text

from toktok.config import Settings, get_settings
from toktok.db.session import init_engine, session_scope
from toktok.main import create_app, sio
from toktok.providers.registry import reset_provider_cache

# Every table the identity surface can touch. Truncating is faster than
# recreating the schema and keeps the pgvector and trigram indexes in place.
TRUNCATE_SQL = text(
    "TRUNCATE TABLE refresh_tokens, profiles, contacts, conversation_members, "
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


@pytest.fixture
async def clean_state() -> AsyncIterator[None]:
    """Empty database and cleared rate-limit counters before each test.

    Rate limits are keyed by client address, and every test shares one, so
    without clearing them the eleventh login test would fail for the wrong
    reason.
    """
    requires_infra()
    cfg = get_settings()
    init_engine(cfg)

    async with session_scope() as db:
        await db.execute(TRUNCATE_SQL)

    redis: Redis = Redis.from_url(cfg.redis_url, decode_responses=True)
    keys = [key async for key in redis.scan_iter("ratelimit:*")]
    if keys:
        await redis.delete(*keys)
    await redis.aclose()

    yield


@pytest.fixture
async def client(clean_state: None) -> AsyncIterator[AsyncClient]:
    """An HTTP client bound to the app in-process, with its own cookie jar.

    ``LifespanManager`` runs startup and shutdown so the database engine and
    Redis client exist, exactly as they would in production.
    """
    app = create_app(sio=sio)
    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as http:
            yield http


@pytest.fixture
async def second_device(client: AsyncClient) -> AsyncIterator[AsyncClient]:
    """A separate client sharing the app but not the cookie jar.

    This is what "signs in on a second device" actually means: a different
    browser with no knowledge of the first one's session.
    """
    app = create_app(sio=sio)
    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as http:
            yield http


# --- helpers ---------------------------------------------------------------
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

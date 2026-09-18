"""Request dependencies.

FastAPI's ``Depends`` is doing the job a DI container did before: one place
that knows how to produce a session, the current user, or a provider.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

import socketio
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.config import Settings, get_settings
from toktok.core.errors import AuthenticationError
from toktok.core.security import TokenClaims, decode_token
from toktok.db.session import get_session_factory

SettingsDep = Annotated[Settings, Depends(get_settings)]

# auto_error=False so a missing header raises our AuthenticationError with a
# consistent body, rather than FastAPI's default shape.
_bearer = HTTPBearer(auto_error=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    """One transaction per request: commit on success, roll back on error."""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


DbSession = Annotated[AsyncSession, Depends(get_db)]


async def get_redis(request: Request) -> Redis:
    redis: Redis = request.app.state.redis
    return redis


RedisDep = Annotated[Redis, Depends(get_redis)]


async def get_sio(request: Request) -> socketio.AsyncServer:
    """The Socket.IO server, so an HTTP mutation can broadcast.

    A message sent over HTTP must reach other devices exactly as one sent over
    the socket does — the web client uses the socket when connected and falls
    back to HTTP when it is not.
    """
    sio: socketio.AsyncServer = request.app.state.sio
    return sio


SioDep = Annotated["socketio.AsyncServer", Depends(get_sio)]


async def get_token_claims(
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> TokenClaims:
    if credentials is None:
        raise AuthenticationError("Sign in to continue.")
    return decode_token(
        credentials.credentials,
        secret=settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
        expected_type="access",
    )


CurrentClaims = Annotated[TokenClaims, Depends(get_token_claims)]


async def get_current_user_id(claims: CurrentClaims) -> str:
    return claims.subject


CurrentUserId = Annotated[str, Depends(get_current_user_id)]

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
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.config import Settings, get_settings
from toktok.core.errors import AuthenticationError, NotFoundError
from toktok.core.permissions import is_platform_admin
from toktok.core.security import TokenClaims, decode_token
from toktok.db.models import User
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


async def get_current_user(db: DbSession, user_id: CurrentUserId) -> User:
    """The signed-in account itself, not just its id.

    Loaded from the database on every request rather than read off the access
    token. A role carried in the token would go stale the moment an admin
    changed it — someone demoted at 10:00 would keep administering until
    their token expired, and someone deactivated would keep working. The cost
    is one indexed primary-key lookup; the alternative is a revocation that
    does not revoke.
    """
    user = await db.scalar(select(User).where(User.id == user_id))
    if user is None or not user.is_active:
        raise AuthenticationError("Sign in to continue.")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def get_current_admin(user: CurrentUser) -> User:
    """Refuse anyone who is not an administrator.

    This is where admin authority is decided — a dependency on the route, not
    a check inside a handler that a later endpoint can forget to copy, and
    certainly not a hidden button in the web app. Every `/v1/admin` route
    depends on this, so an endpoint added without it does not silently become
    public: it has no access to the actor at all.

    "Not found" rather than "forbidden" is deliberate. A normal user probing
    the admin surface learns nothing about whether it exists.
    """
    if not is_platform_admin(user.platform_role):
        raise NotFoundError("No such endpoint.")
    return user


CurrentAdmin = Annotated[User, Depends(get_current_admin)]

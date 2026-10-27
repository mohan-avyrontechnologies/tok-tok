"""Authentication.

The interesting part is refresh rotation. Each refresh token is single-use:
presenting one revokes it and issues a replacement, and the old row records
which token replaced it. If a token that was already used comes back, the
only explanations are a stolen token or a cloned device — so the whole chain
for that user is revoked and every session is forced to sign in again.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from toktok.config import Settings
from toktok.core import person_names
from toktok.core.errors import AuthenticationError, ConflictError, NotFoundError
from toktok.core.ids import new_id
from toktok.core.permissions import PlatformRole
from toktok.core.security import (
    create_token,
    hash_password,
    hash_refresh_token,
    needs_rehash,
    new_refresh_token_value,
    verify_password,
)
from toktok.db.models import Profile, RefreshToken, User
from toktok.logging import get_logger
from toktok.modules.auth.schemas import AuthSession, UserSummary

log = get_logger(__name__)

# Verified against on a failed lookup so that "no such account" and "wrong
# password" take the same time. Without this, response latency tells an
# attacker which email addresses are registered.
_DUMMY_HASH = hash_password("timing-equalisation-placeholder")

# How long after a rotation a replay is treated as a benign race rather than a
# stolen token. Long enough to cover a slow round trip and a client retry,
# short enough that a real attacker gains nothing from it.
REPLAY_GRACE = dt.timedelta(seconds=15)


class IssuedSession:
    """Internal carrier: the raw refresh token never enters a response model
    unless the client is native."""

    def __init__(self, session: AuthSession, refresh_token: str) -> None:
        self.session = session
        self.refresh_token = refresh_token


class AuthService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    # -- registration -----------------------------------------------------
    async def register(
        self,
        *,
        email: str,
        password: str,
        first_name: str,
        last_name: str | None,
        #: What to call them, which is not always the first name — see
        #: `RegisterRequest.settle_the_name`. A split is a guess, and a guess
        #: does not get to rename anybody.
        display_name: str,
        #: Whether the halves were typed rather than split out of one string.
        #: See `RegisterRequest.names_are_theirs`.
        names_confirmed: bool,
        preferred_language: str,
        user_agent: str | None,
        ip_address: str | None,
        phone: str | None = None,
        role: str | None = None,
        department: str | None = None,
    ) -> IssuedSession:
        existing = await self.db.scalar(select(User.id).where(User.email == email))
        if existing is not None:
            # Registration cannot hide that an address is taken — the user has
            # to be told. Login and password reset stay non-enumerable.
            raise ConflictError("An account already exists for that email.")

        if phone is not None:
            taken = await self.db.scalar(select(User.id).where(User.phone == phone))
            if taken is not None:
                raise ConflictError("An account already uses that phone number.")

        user = User(
            id=new_id(),
            email=email,
            phone=phone,
            password_hash=hash_password(password),
            preferred_language=preferred_language,
            # Validated at the edge: the schema refuses any privileged role, so
            # whatever arrives here is an employee role or nothing. Falling back
            # to EMPLOYEE rather than USER gives new accounts a meaningful place
            # in the organisation instead of the pre-roles default.
            platform_role=role or PlatformRole.EMPLOYEE.value,
            department=department,
        )
        whole = person_names.full_name(first_name, last_name)
        user.profile = Profile(
            user_id=user.id,
            display_name=display_name,
            first_name=first_name,
            last_name=last_name,
            # Null when the halves came out of a split rather than out of a
            # form, which is the same guess the migration makes and gets the
            # same treatment: the client asks once. A client sending both
            # halves has already asked.
            names_confirmed_at=dt.datetime.now(dt.UTC) if names_confirmed else None,
            # Seeded with both surfaces. The full name is the one that makes
            # two people with one first name tellable apart, so it has to be
            # something the resolver can match on from the first minute —
            # see `core/person_names.py`.
            name_variants=[display_name] if whole == display_name else [display_name, whole],
        )
        self.db.add(user)
        await self.db.flush()

        log.info("auth.registered", user_id=user.id)
        return await self._issue(user, user_agent=user_agent, ip_address=ip_address)

    # -- login ------------------------------------------------------------
    async def login(
        self,
        *,
        email: str,
        password: str,
        user_agent: str | None,
        ip_address: str | None,
    ) -> IssuedSession:
        user = await self._load_user(email=email)

        if user is None or user.password_hash is None:
            verify_password(password, _DUMMY_HASH)
            raise AuthenticationError("That email or password is not correct.")

        if not verify_password(password, user.password_hash):
            log.info("auth.login_failed", user_id=user.id)
            raise AuthenticationError("That email or password is not correct.")

        if not user.is_active:
            raise AuthenticationError("That account has been disabled.")

        # Transparently upgrade the stored hash if our parameters have moved on.
        if needs_rehash(user.password_hash):
            user.password_hash = hash_password(password)

        log.info("auth.login", user_id=user.id)
        return await self._issue(user, user_agent=user_agent, ip_address=ip_address)

    # -- refresh ----------------------------------------------------------
    async def refresh(
        self,
        *,
        refresh_token: str,
        user_agent: str | None,
        ip_address: str | None,
    ) -> IssuedSession:
        token_hash = hash_refresh_token(refresh_token)
        record = await self.db.scalar(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        )

        if record is None:
            raise AuthenticationError("That session is no longer valid.")

        if record.revoked_at is not None:
            # Why this token was revoked decides how alarmed to be.
            #
            # Rotated (replaced_by_id set) and now presented again: somebody
            # holds a token that was already spent, so either it was stolen or
            # a device was cloned. We cannot tell which session is the
            # attacker's, so all of them end.
            #
            # Revoked by signing out (no replacement): just a stale client
            # retrying. Rejecting it is right; ending the user's other
            # sessions over it would mean signing out on a phone logs you out
            # of your laptop.
            if record.replaced_by_id is None:
                raise AuthenticationError("That session has ended. Please sign in again.")

            # Two honest requests can race: a client fires a refresh twice
            # (React StrictMode, two tabs restoring at once, a retry after a
            # timeout) and the second carries the token the first has just
            # spent, because the replacement had not arrived yet. That is not
            # theft, and signing the person out of every device over it would
            # be a self-inflicted denial of service.
            #
            # Inside a short window, reject the request and stop there. The
            # client already holds — or is about to hold — the replacement.
            # An attacker replaying inside the window is still refused; they
            # simply do not get to destroy the victim's other sessions.
            age = dt.datetime.now(dt.UTC) - record.revoked_at
            if age <= REPLAY_GRACE:
                log.info("auth.refresh_replay_within_grace", user_id=record.user_id)
                raise AuthenticationError(
                    "That request crossed with another one. Please try again."
                )

            await self.revoke_all(record.user_id)
            # Commit before raising. The request wrapper rolls back on an
            # exception, which would otherwise discard the revocation and
            # leave the stolen session alive — the failure this whole branch
            # exists to prevent.
            await self.db.commit()
            log.warning("auth.refresh_reuse_detected", user_id=record.user_id)
            raise AuthenticationError(
                "That session was already used. Everyone has been signed out "
                "as a precaution — please sign in again."
            )

        if record.expires_at <= dt.datetime.now(dt.UTC):
            raise AuthenticationError("That session has expired.")

        user = await self._load_user(user_id=record.user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("That account is no longer available.")

        issued = await self._issue(user, user_agent=user_agent, ip_address=ip_address)

        record.revoked_at = dt.datetime.now(dt.UTC)
        record.replaced_by_id = await self.db.scalar(
            select(RefreshToken.id).where(
                RefreshToken.token_hash == hash_refresh_token(issued.refresh_token)
            )
        )
        return issued

    # -- logout -----------------------------------------------------------
    async def logout(self, *, refresh_token: str | None, user_id: str, all_sessions: bool) -> None:
        if all_sessions:
            await self.revoke_all(user_id)
            return

        if refresh_token is None:
            return

        await self.db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.token_hash == hash_refresh_token(refresh_token),
                RefreshToken.user_id == user_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=dt.datetime.now(dt.UTC))
        )

    async def revoke_all(self, user_id: str) -> None:
        await self.db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=dt.datetime.now(dt.UTC))
        )

    # -- current user -----------------------------------------------------
    async def current_user(self, user_id: str) -> User:
        user = await self._load_user(user_id=user_id)
        if user is None or not user.is_active:
            raise NotFoundError("That account no longer exists.")
        return user

    # -- internals --------------------------------------------------------
    async def _load_user(
        self, *, user_id: str | None = None, email: str | None = None
    ) -> User | None:
        stmt = select(User).options(selectinload(User.profile))
        if user_id is not None:
            stmt = stmt.where(User.id == user_id)
        elif email is not None:
            stmt = stmt.where(User.email == email)
        else:  # pragma: no cover - programmer error
            raise ValueError("Provide user_id or email.")
        result: User | None = await self.db.scalar(stmt)
        return result

    async def _issue(
        self, user: User, *, user_agent: str | None, ip_address: str | None
    ) -> IssuedSession:
        now = dt.datetime.now(dt.UTC)

        access_token = create_token(
            subject=user.id,
            token_type="access",
            secret=self.settings.jwt_secret,
            algorithm=self.settings.jwt_algorithm,
            ttl_seconds=self.settings.access_token_ttl_seconds,
            jti=new_id(),
            now=now,
        )

        refresh_value = new_refresh_token_value()
        self.db.add(
            RefreshToken(
                id=new_id(),
                user_id=user.id,
                token_hash=hash_refresh_token(refresh_value),
                expires_at=now + dt.timedelta(seconds=self.settings.refresh_token_ttl_seconds),
                user_agent=(user_agent or "")[:255] or None,
                ip_address=(ip_address or "")[:64] or None,
            )
        )
        await self.db.flush()

        return IssuedSession(
            session=AuthSession(
                access_token=access_token,
                expires_in=self.settings.access_token_ttl_seconds,
                user=to_summary(user),
            ),
            refresh_token=refresh_value,
        )


def to_summary(user: User) -> UserSummary:
    profile = user.profile
    return UserSummary(
        id=user.id,
        email=user.email,
        display_name=profile.display_name if profile else "",
        first_name=profile.first_name if profile else "",
        last_name=profile.last_name if profile else None,
        names_confirmed_at=profile.names_confirmed_at if profile else None,
        avatar_url=profile.avatar_url if profile else None,
        preferred_language=user.preferred_language,
        platform_role=user.platform_role,
        # Carried on the session so a client knows who it is looking at
        # without a second call — the web app decides whether to show the
        # admin link from this, and the phone shows the department on a
        # profile. Neither is an authorisation decision: the backend checks
        # the role again on every admin request.
        department=user.department,
        phone=user.phone,
    )

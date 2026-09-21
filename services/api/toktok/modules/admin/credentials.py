"""Getting somebody back into their account.

Two ways, and they are not equivalent:

- A **reset link** is the one to reach for. The person chooses their own
  password, so it is never spoken aloud, never sits in a chat log, and never
  has to be read back correctly over a phone.
- A **temporary password** exists because sometimes the link cannot be
  delivered — no email configured, somebody standing at your desk. The
  administrator sees it once and passes it on.

Both revoke every existing session. A password change that leaves old
sessions alive has not actually taken the account back.

What neither does is reveal the old password. Passwords are stored as argon2
hashes and cannot be read out; an administrator can replace one, never see
it.
"""

from __future__ import annotations

import datetime as dt
import secrets
from typing import Any, cast

from sqlalchemy import CursorResult, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from toktok.core.errors import NotFoundError, ValidationError
from toktok.core.ids import new_id
from toktok.core.security import (
    hash_password,
    hash_refresh_token,
    new_refresh_token_value,
)
from toktok.db.models import PasswordReset, RefreshToken, User
from toktok.logging import get_logger

log = get_logger(__name__)

# Long enough to be awkward to guess, short enough that an account is not
# left resettable for a week because somebody forgot to send the link.
RESET_TOKEN_TTL_HOURS = 24

# A temporary password is read aloud or typed from a sticky note, so it is
# built from words rather than symbols. Three words and four digits is
# stronger than the eight random characters people actually choose, and can
# be dictated over a phone without spelling anything out.
_WORDS = (
    "harbour",
    "lantern",
    "meadow",
    "cobalt",
    "thistle",
    "granite",
    "willow",
    "ember",
    "quartz",
    "saffron",
    "cedar",
    "marble",
    "copper",
    "juniper",
    "anchor",
    "beacon",
    "cinder",
    "driftwood",
    "fennel",
    "gable",
)


def generate_temporary_password() -> str:
    """A password a person can be told over the phone and still type right."""
    words = "-".join(secrets.choice(_WORDS) for _ in range(3))
    return f"{words}-{secrets.randbelow(9000) + 1000}"


class CredentialService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _load(self, user_id: str) -> User:
        user = await self.db.scalar(select(User).where(User.id == user_id))
        if user is None:
            raise NotFoundError("No such user.")
        return user

    async def _revoke_sessions(self, user_id: str) -> int:
        """End every signed-in session for this account.

        Without this a stolen session survives the password change, which is
        the one thing changing a password is supposed to stop.
        """
        # `execute` is typed as returning a plain Result; an UPDATE actually
        # returns a CursorResult, which is the one that knows how many rows
        # it touched.
        result = cast(
            CursorResult[Any],
            await self.db.execute(
                update(RefreshToken)
                .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
                .values(revoked_at=func.now())
            ),
        )
        return result.rowcount or 0

    async def issue_temporary_password(self, *, actor: User, user_id: str) -> tuple[str, int]:
        """Replace somebody's password with one the admin can pass on.

        Returned exactly once, in this response. It is not stored in
        readable form and there is no endpoint that can show it again — if
        the administrator loses it, they issue another.
        """
        user = await self._load(user_id)
        password = generate_temporary_password()
        user.password_hash = hash_password(password)

        # Any outstanding reset links are void: the credential they were
        # issued against no longer exists.
        await self.db.execute(
            update(PasswordReset)
            .where(PasswordReset.user_id == user_id, PasswordReset.used_at.is_(None))
            .values(used_at=func.now())
        )
        revoked = await self._revoke_sessions(user_id)
        await self.db.flush()

        log.info(
            "admin.temporary_password_issued",
            actor_id=actor.id,
            user_id=user_id,
            sessions_revoked=revoked,
        )
        return password, revoked

    async def issue_reset_link(self, *, actor: User, user_id: str) -> tuple[str, dt.datetime]:
        """Mint a single-use ticket for the person to choose their own password.

        Returns the raw token — the only time it exists outside the URL. The
        database keeps a hash, so the link cannot be recovered from a backup
        or a leaked dump.
        """
        user = await self._load(user_id)

        # One live link at a time. Two outstanding tickets means the older
        # one is a loose end nobody is tracking.
        await self.db.execute(
            update(PasswordReset)
            .where(PasswordReset.user_id == user_id, PasswordReset.used_at.is_(None))
            .values(used_at=func.now())
        )

        raw = new_refresh_token_value()
        expires_at = dt.datetime.now(dt.UTC) + dt.timedelta(hours=RESET_TOKEN_TTL_HOURS)
        self.db.add(
            PasswordReset(
                id=new_id(),
                user_id=user.id,
                token_hash=hash_refresh_token(raw),
                expires_at=expires_at,
                issued_by_id=actor.id,
            )
        )
        await self.db.flush()

        log.info("admin.reset_link_issued", actor_id=actor.id, user_id=user_id)
        return raw, expires_at

    async def redeem(self, *, token: str, new_password: str) -> User:
        """Spend a reset ticket and set the password it was issued for.

        Every failure reports the same sentence. Distinguishing "no such
        token" from "expired" from "already used" would let someone probe
        which links had once been real.
        """
        invalid = ValidationError("That reset link is not valid. Ask for a new one.")

        record = await self.db.scalar(
            select(PasswordReset).where(PasswordReset.token_hash == hash_refresh_token(token))
        )
        if record is None or record.used_at is not None:
            raise invalid
        if record.expires_at <= dt.datetime.now(dt.UTC):
            raise invalid

        user = await self.db.scalar(select(User).where(User.id == record.user_id))
        if user is None or not user.is_active:
            raise invalid

        user.password_hash = hash_password(new_password)
        # Marked used before anything else can go wrong, so a retry cannot
        # spend the same ticket twice.
        record.used_at = dt.datetime.now(dt.UTC)
        revoked = await self._revoke_sessions(user.id)
        await self.db.flush()

        log.info("auth.password_reset", user_id=user.id, sessions_revoked=revoked)
        return user

    async def change_own_password(
        self, *, user: User, current_password: str, new_password: str
    ) -> int:
        """Change your own password, proving you know the current one.

        The current password is required even though the caller is already
        authenticated: an unattended browser is the ordinary way a session
        ends up in the wrong hands, and the check is what stops that
        becoming a permanent takeover.
        """
        from toktok.core.security import verify_password

        if not user.password_hash or not verify_password(current_password, user.password_hash):
            raise ValidationError("That is not your current password.")
        if current_password == new_password:
            raise ValidationError("That is the password you already have.")

        user.password_hash = hash_password(new_password)
        # Every other session, and this one too. Signing back in once is a
        # small price for knowing nothing else is still holding the account.
        revoked = await self._revoke_sessions(user.id)
        await self.db.flush()

        log.info("auth.password_changed", user_id=user.id, sessions_revoked=revoked)
        return revoked

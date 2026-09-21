"""Making the first administrator.

Every other admin is made by an existing one. This is how the first exists,
and it is deliberately not reachable over HTTP: it runs on the machine, by
somebody who already has the database, so there is no endpoint that could be
found, brute-forced or left enabled by accident.

    npm run admin:grant -- someone@example.com

Promoting an existing account rather than creating one keeps a single
identity per person: the admin signs up like everybody else and is then
granted authority, instead of having a second, parallel account.
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from sqlalchemy import func, select

from toktok.config import get_settings
from toktok.core.permissions import PlatformRole
from toktok.db.models import Profile, User
from toktok.db.session import dispose_engine, init_engine, session_scope


async def grant(email: str, *, role: PlatformRole) -> int:
    """Give an existing account a privileged role. Returns a process exit code."""
    init_engine(get_settings())
    try:
        async with session_scope() as db:
            normalised = email.strip().lower()
            row = (
                await db.execute(
                    select(User, Profile)
                    .join(Profile, Profile.user_id == User.id)
                    .where(User.email == normalised)
                )
            ).first()

            if row is None:
                print(f"No account found for {normalised!r}.")
                print("Register that address in the app first, then run this again.")
                return 1

            user, profile = row
            previous = user.platform_role
            user.platform_role = role.value
            # A deactivated admin cannot administer anything, and somebody
            # running this plainly intends the account to work.
            user.is_active = True

            print(f"{profile.display_name} <{normalised}>")
            print(f"  role: {previous} -> {role.value}")
            return 0
    finally:
        await dispose_engine()


async def show() -> int:
    """List who currently holds authority, so it can be audited at a glance."""
    init_engine(get_settings())
    try:
        async with session_scope() as db:
            rows = (
                await db.execute(
                    select(User, Profile)
                    .join(Profile, Profile.user_id == User.id)
                    .where(
                        User.platform_role.in_(
                            [PlatformRole.ADMIN.value, PlatformRole.SUPER_ADMIN.value]
                        )
                    )
                    .order_by(User.created_at)
                )
            ).all()
            total = await db.scalar(select(func.count()).select_from(User)) or 0

        if not rows:
            print("No administrators yet.")
            print("Grant one with:  npm run admin:grant -- someone@example.com")
            return 0

        print(f"{len(rows)} administrator(s) of {total} account(s):")
        for user, profile in rows:
            state = "" if user.is_active else "  (deactivated)"
            print(f"  {user.platform_role:12} {profile.display_name} <{user.email}>{state}")
        return 0
    finally:
        await dispose_engine()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="toktok-admin",
        description="Grant or inspect Tok-Tok administrators.",
    )
    parser.add_argument(
        "email",
        nargs="?",
        help="Address of an existing account to promote. Omit to list current admins.",
    )
    parser.add_argument(
        "--super",
        dest="super_admin",
        action="store_true",
        help="Grant super_admin, which may also create other super admins.",
    )
    parser.add_argument(
        "--revoke",
        action="store_true",
        help="Return the account to an ordinary employee role.",
    )
    args = parser.parse_args(argv)

    if not args.email:
        return asyncio.run(show())

    if args.revoke:
        role = PlatformRole.EMPLOYEE
    elif args.super_admin:
        role = PlatformRole.SUPER_ADMIN
    else:
        role = PlatformRole.ADMIN
    return asyncio.run(grant(args.email, role=role))


if __name__ == "__main__":
    sys.exit(main())

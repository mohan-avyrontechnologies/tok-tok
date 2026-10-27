"""Auth module — registration, login, refresh rotation and sign-out.

The web/native split is handled in exactly one place, ``_respond``: native
clients receive the refresh token in the body, browsers receive it as an
httpOnly cookie they cannot read. Everything below that is identical, which
is what keeps one backend serving three clients.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from toktok.api.deps import CurrentUser, CurrentUserId, DbSession, SettingsDep
from toktok.api.rate_limit import login_rate_limit, refresh_rate_limit, register_rate_limit
from toktok.config import Settings
from toktok.core.errors import AuthenticationError
from toktok.modules.admin.credentials import CredentialService
from toktok.modules.auth.schemas import (
    AuthSession,
    ChangePasswordRequest,
    ClientPlatform,
    ForgotPasswordRequest,
    LoginRequest,
    LogoutRequest,
    PasswordResetRequest,
    RefreshRequest,
    RegisterRequest,
    UserSummary,
)
from toktok.modules.auth.service import AuthService, IssuedSession, to_summary
from toktok.providers.interfaces import MailProvider
from toktok.providers.registry import get_mail_provider

router = APIRouter(prefix="/auth", tags=["auth"])


#: The mail transport, for the one message this module sends. Resolved
#: through the registry so the driver is configuration — the stub logs the
#: link, which is what makes this flow testable with no relay at all.
MailDep = Annotated[MailProvider, Depends(get_mail_provider)]
REFRESH_COOKIE = "toktok_refresh"
# Scoped to the refresh and logout paths: no other request should ever carry
# this cookie, so nothing else can be tricked into acting on it.
REFRESH_COOKIE_PATH = "/v1/auth"


def _respond(
    issued: IssuedSession,
    *,
    platform: ClientPlatform,
    response: Response,
    settings: Settings,
) -> AuthSession:
    if platform == "web":
        response.set_cookie(
            REFRESH_COOKIE,
            issued.refresh_token,
            max_age=settings.refresh_token_ttl_seconds,
            httponly=True,
            secure=settings.is_production,
            # Lax rather than Strict so following a link back into the app
            # keeps the session; the cookie is only ever acted on by POSTs
            # to /v1/auth, which Lax already blocks cross-site.
            samesite="lax",
            path=REFRESH_COOKIE_PATH,
        )
        return issued.session

    # Native clients have no cookie jar we control; they store this in the
    # platform keychain.
    return issued.session.model_copy(update={"refresh_token": issued.refresh_token})


@router.post(
    "/register",
    response_model=AuthSession,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(register_rate_limit)],
    summary="Create an account",
)
async def register(
    body: RegisterRequest,
    request: Request,
    response: Response,
    db: DbSession,
    settings: SettingsDep,
) -> AuthSession:
    issued = await AuthService(db, settings).register(
        email=body.email,
        password=body.password,
        # All three set by the schema's validator, whichever shape arrived.
        # `display_name` is the name as given when the halves came out of a
        # split, and derived from them when they were typed — see there.
        first_name=body.first_name or "",
        last_name=body.last_name,
        display_name=body.display_name or "",
        names_confirmed=body.names_are_theirs,
        preferred_language=body.preferred_language,
        phone=body.phone,
        role=body.role.value if body.role else None,
        department=body.department,
        user_agent=request.headers.get("user-agent"),
        ip_address=request.client.host if request.client else None,
    )
    return _respond(issued, platform=body.platform, response=response, settings=settings)


@router.post(
    "/login",
    response_model=AuthSession,
    dependencies=[Depends(login_rate_limit)],
    summary="Sign in",
)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: DbSession,
    settings: SettingsDep,
) -> AuthSession:
    issued = await AuthService(db, settings).login(
        email=body.email,
        password=body.password,
        user_agent=request.headers.get("user-agent"),
        ip_address=request.client.host if request.client else None,
    )
    return _respond(issued, platform=body.platform, response=response, settings=settings)


@router.post(
    "/refresh",
    response_model=AuthSession,
    dependencies=[Depends(refresh_rate_limit)],
    summary="Exchange a refresh token for a new session",
)
async def refresh(
    body: RefreshRequest,
    request: Request,
    response: Response,
    db: DbSession,
    settings: SettingsDep,
) -> AuthSession:
    token = body.refresh_token or request.cookies.get(REFRESH_COOKIE)
    if not token:
        raise AuthenticationError("Sign in to continue.")

    issued = await AuthService(db, settings).refresh(
        refresh_token=token,
        user_agent=request.headers.get("user-agent"),
        ip_address=request.client.host if request.client else None,
    )
    return _respond(issued, platform=body.platform, response=response, settings=settings)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Sign out of this device, or everywhere",
)
async def logout(
    body: LogoutRequest,
    request: Request,
    response: Response,
    db: DbSession,
    settings: SettingsDep,
    user_id: CurrentUserId,
) -> None:
    await AuthService(db, settings).logout(
        refresh_token=body.refresh_token or request.cookies.get(REFRESH_COOKIE),
        user_id=user_id,
        all_sessions=body.all_sessions,
    )
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_COOKIE_PATH)


@router.get("/me", response_model=UserSummary, summary="The signed-in account")
async def me(
    db: DbSession,
    settings: SettingsDep,
    user_id: CurrentUserId,
) -> UserSummary:
    return to_summary(await AuthService(db, settings).current_user(user_id))


@router.post(
    "/password/reset",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(login_rate_limit)],
    summary="Set a new password using a reset link",
)
async def reset_password(body: PasswordResetRequest, db: DbSession) -> None:
    """Unauthenticated on purpose — the token is the credential.

    Being locked out is the whole reason somebody is here, so requiring a
    session would make the endpoint useless. Rate-limited on the same bucket
    as sign-in, because a reset token is guessable in exactly the way a
    password is.

    Every failure says the same thing. Telling apart "no such token" from
    "expired" from "already used" would let somebody map which links had
    once been real.
    """
    await CredentialService(db).redeem(token=body.token, new_password=body.password)


@router.post(
    "/password/change",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Change your own password",
)
async def change_password(body: ChangePasswordRequest, db: DbSession, user: CurrentUser) -> None:
    """Every session ends, including this one.

    Signing back in once is a small price for knowing nothing else is still
    holding the account — which is the point of changing a password at all.
    """
    await CredentialService(db).change_own_password(
        user=user,
        current_password=body.current_password,
        new_password=body.new_password,
    )


@router.post(
    "/password/forgot",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(login_rate_limit)],
    summary="Ask for a password reset link",
)
async def forgot_password(
    body: ForgotPasswordRequest,
    db: DbSession,
    settings: SettingsDep,
    mail: MailDep,
) -> None:
    """Unauthenticated, and deliberately uninformative.

    202 whether or not that address has an account. Answering "no such user"
    would turn this into a membership oracle: feed it a list of addresses and
    learn which belong to real people here, which is the opening move of both a
    credential-stuffing run and a targeted phishing message.

    Rate-limited on the sign-in bucket. Without it this is a way to make the
    server send mail to an arbitrary address on demand, which is a spam relay
    with extra steps even though the body is fixed.

    202 rather than 204: something was accepted and may yet happen
    asynchronously from the caller's point of view. There is nothing to return.
    """
    await CredentialService(db).request_reset(email=body.email, mail=mail, settings=settings)

"""Google login routes, included only when AUTH_MODE=prod (TDD §7.1 and §8).

Both are browser navigations, not API calls, so they answer with redirects:
to Google, and back to the frontend. A failed login lands on
`FRONTEND_URL/login?error=<reason>`; the details are logged, not shown.
"""

import logging
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.google import (
    FLOW_TTL,
    GoogleIdentity,
    GoogleLoginError,
    GoogleOAuth,
    decode_flow,
    encode_flow,
    new_flow,
)
from app.auth.session import AppSettings, SigningKey, set_session_cookies, utcnow
from app.auth.tokens import issue_tokens
from app.db.models import User
from app.db.repositories import UserRepository
from app.db.session import Session
from app.settings import Settings

logger = logging.getLogger(__name__)

GOOGLE_PROVIDER = "google"
FLOW_COOKIE = "google_flow"
FLOW_COOKIE_PATH = "/api/v1/auth/google"

router = APIRouter(prefix="/auth/google", tags=["auth"])


def google_client(settings: Settings) -> GoogleOAuth:
    """Settings guarantees these values when AUTH_MODE=prod."""
    assert settings.google_client_id is not None
    assert settings.google_client_secret is not None
    assert settings.google_redirect_uri is not None
    return GoogleOAuth(
        settings.google_client_id,
        settings.google_client_secret.get_secret_value(),
        settings.google_redirect_uri,
    )


def app_google(request: Request) -> GoogleOAuth:
    google: GoogleOAuth = request.app.state.google
    return google


Google = Annotated[GoogleOAuth, Depends(app_google)]


def _redirect(url: str, settings: Settings) -> RedirectResponse:
    response = RedirectResponse(url, status_code=302)
    # Used once: removed on the way back, whatever the outcome.
    response.delete_cookie(
        FLOW_COOKIE,
        path=FLOW_COOKIE_PATH,
        secure=settings.environment == "production",
        httponly=True,
        samesite="lax",
    )
    return response


@router.get("/login", status_code=302, response_class=RedirectResponse)
async def google_login(settings: AppSettings, key: SigningKey, google: Google) -> RedirectResponse:
    flow = new_flow()
    response = RedirectResponse(google.authorization_url(flow), status_code=302)
    response.set_cookie(
        FLOW_COOKIE,
        encode_flow(flow, key, utcnow()),
        max_age=int(FLOW_TTL.total_seconds()),
        path=FLOW_COOKIE_PATH,
        secure=settings.environment == "production",
        httponly=True,
        # Lax, not Strict: the callback is a navigation coming from Google's site.
        samesite="lax",
    )
    return response


@router.get("/callback", status_code=302, response_class=RedirectResponse)
async def google_callback(
    session: Session,
    settings: AppSettings,
    key: SigningKey,
    google: Google,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    flow_cookie: Annotated[str | None, Cookie(alias=FLOW_COOKIE)] = None,
) -> RedirectResponse:
    try:
        if error is not None:
            # access_denied when the user cancels on Google's page.
            reason = "access_denied" if error == "access_denied" else "google_login_failed"
            raise GoogleLoginError(reason, f"Google returned error={error}")
        if flow_cookie is None or code is None or state is None:
            raise GoogleLoginError("google_login_failed", "missing code, state or flow cookie")
        flow = decode_flow(flow_cookie, key)
        if state != flow.state:
            raise GoogleLoginError("google_login_failed", "state does not match the flow cookie")
        id_token = await google.exchange_code(code, flow.code_verifier)
        identity = await google.verify_id_token(id_token, flow.nonce)
        user = await _upsert_user(session, identity)
        tokens = await issue_tokens(session, user.id, key, utcnow())
        await session.commit()
    except GoogleLoginError as exc:
        logger.warning("Google login failed: %s", exc)
        return _redirect(f"{settings.frontend_url}/login?error={exc.reason}", settings)

    response = _redirect(f"{settings.frontend_url}/projects", settings)
    set_session_cookies(response, tokens, secure=settings.environment == "production")
    return response


async def _upsert_user(session: AsyncSession, identity: GoogleIdentity) -> User:
    """Just-in-time provisioning keyed on Google's `sub`; email and name follow Google."""
    users = UserRepository(session)
    user = await users.get_by_external_sub(identity.sub)
    try:
        if user is None:
            user = await users.add(
                User(
                    email=identity.email,
                    display_name=identity.name,
                    auth_provider=GOOGLE_PROVIDER,
                    external_sub=identity.sub,
                )
            )
        else:
            user.email = identity.email
            user.display_name = identity.name or user.display_name
            await session.flush()
    except IntegrityError as exc:
        # Another account already has this email. Accounts are not merged by email:
        # a dev account with the same address belongs to whoever registered it.
        await session.rollback()
        raise GoogleLoginError("email_taken", "another account has this email") from exc
    return user

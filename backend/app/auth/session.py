"""The browser session: the two cookies and the `current_user` dependency (TDD §8).

Both cookies are HttpOnly and SameSite=Lax, and Secure in production. The
access cookie is sent with every API request; the refresh cookie only to
`/api/v1/auth`, the routes that refresh and log out, so it is not exposed to
the rest of the API.
"""

import logging
import secrets
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Request, Response

from app.api.errors import UnauthorizedError
from app.auth.tokens import (
    ACCESS_TOKEN_TTL,
    REFRESH_TOKEN_TTL,
    InvalidAccessTokenError,
    IssuedTokens,
    decode_access_token,
)
from app.db.models import User
from app.db.repositories import UserRepository
from app.db.session import Session
from app.settings import Settings

logger = logging.getLogger(__name__)

ACCESS_COOKIE = "access_token"
REFRESH_COOKIE = "refresh_token"
ACCESS_COOKIE_PATH = "/api/v1"
REFRESH_COOKIE_PATH = "/api/v1/auth"


def signing_key(settings: Settings) -> str:
    """JWT_SECRET_KEY, or in AUTH_MODE=dev a random key when it is unset.

    Settings guarantees a key in AUTH_MODE=prod. A random key means every
    session ends when the API restarts, which is acceptable for development.
    """
    if settings.jwt_secret_key is not None:
        return settings.jwt_secret_key.get_secret_value()
    logger.warning("JWT_SECRET_KEY is not set; sessions end when the API restarts")
    return secrets.token_urlsafe(32)


def utcnow() -> datetime:
    return datetime.now(UTC)


def set_session_cookies(response: Response, tokens: IssuedTokens, *, secure: bool) -> None:
    response.set_cookie(
        ACCESS_COOKIE,
        tokens.access_token,
        max_age=int(ACCESS_TOKEN_TTL.total_seconds()),
        path=ACCESS_COOKIE_PATH,
        secure=secure,
        httponly=True,
        samesite="lax",
    )
    response.set_cookie(
        REFRESH_COOKIE,
        tokens.refresh_token,
        max_age=int(REFRESH_TOKEN_TTL.total_seconds()),
        path=REFRESH_COOKIE_PATH,
        secure=secure,
        httponly=True,
        samesite="lax",
    )


def clear_session_cookies(response: Response, *, secure: bool) -> None:
    # A cookie is only removed when the path and attributes match the ones it was set with.
    for name, path in ((ACCESS_COOKIE, ACCESS_COOKIE_PATH), (REFRESH_COOKIE, REFRESH_COOKIE_PATH)):
        response.delete_cookie(name, path=path, secure=secure, httponly=True, samesite="lax")


def app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def app_signing_key(request: Request) -> str:
    key: str = request.app.state.jwt_key
    return key


AppSettings = Annotated[Settings, Depends(app_settings)]
SigningKey = Annotated[str, Depends(app_signing_key)]


async def current_user(request: Request, session: Session, key: SigningKey) -> User:
    """The signed-in user, or 401. Deleted users are rejected although their token is valid."""
    token = request.cookies.get(ACCESS_COOKIE)
    if token is None:
        raise UnauthorizedError("Not signed in")
    try:
        user_id = decode_access_token(token, key)
    except InvalidAccessTokenError as exc:
        raise UnauthorizedError("The session has expired or is not valid") from exc
    user = await UserRepository(session).get(user_id)
    if user is None:
        raise UnauthorizedError("The session has expired or is not valid")
    return user


CurrentUser = Annotated[User, Depends(current_user)]

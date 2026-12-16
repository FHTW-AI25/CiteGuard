"""Auth routes (TDD §7.1 and §8).

`router` holds the routes of both modes. `dev_router` is included only when
AUTH_MODE=dev, so in prod its paths do not exist and answer 404. The Google
routes for AUTH_MODE=prod follow in a later change.
"""

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Cookie, Response, status
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy.exc import IntegrityError

from app.api.errors import ConflictError, Problem, UnauthorizedError
from app.auth.passwords import hash_password_async, needs_rehash, verify_password_async
from app.auth.session import (
    REFRESH_COOKIE,
    AppSettings,
    CurrentUser,
    SigningKey,
    clear_session_cookies,
    set_session_cookies,
    utcnow,
)
from app.auth.tokens import issue_tokens, revoke_refresh_token, rotate_refresh_token
from app.db.models import User
from app.db.repositories import UserRepository
from app.db.session import Session

DEV_PROVIDER = "dev_local"
MIN_PASSWORD_LENGTH = 8
# Argon2 accepts any length; the cap only keeps a request from hashing megabytes.
MAX_PASSWORD_LENGTH = 1024


class InvalidCredentialsError(UnauthorizedError):
    code = "invalid_credentials"


class EmailTakenError(ConflictError):
    code = "email_taken"


def normalize_email(value: str) -> str:
    """Lower-case and trimmed, so that one address cannot register twice.

    Deliberately loose: a full address grammar would reject the `.local`
    domain of the demo account, and in dev mode nobody sends mail to it.
    """
    email = value.strip().lower()
    local, at, domain = email.partition("@")
    if not at or not local or not domain or "@" in domain or any(c.isspace() for c in email):
        raise ValueError("not an email address")
    return email


Email = Annotated[str, Field(max_length=254), AfterValidator(normalize_email)]


class LoginRequest(BaseModel):
    email: Email
    # No minimum: a login only checks, it never sets the password.
    password: str = Field(max_length=MAX_PASSWORD_LENGTH)


class RegisterRequest(BaseModel):
    email: Email
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_LENGTH)
    display_name: str | None = Field(default=None, max_length=200)


class UserOut(BaseModel):
    id: UUID
    email: str
    display_name: str | None
    auth_provider: str

    @classmethod
    def of(cls, user: User) -> "UserOut":
        return cls(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            auth_provider=user.auth_provider,
        )


class AuthConfig(BaseModel):
    mode: Literal["dev", "prod"]
    google_client_id: str | None = None


UNAUTHORIZED: dict[int | str, dict[str, Any]] = {
    401: {"model": Problem, "description": "Not signed in"}
}

router = APIRouter(prefix="/auth", tags=["auth"])
dev_router = APIRouter(prefix="/auth/dev", tags=["auth"])


@router.get("/config")
async def auth_config(settings: AppSettings) -> AuthConfig:
    """Which login the frontend shows. The Google client ID is public by design."""
    if settings.auth_mode == "prod":
        return AuthConfig(mode="prod", google_client_id=settings.google_client_id)
    return AuthConfig(mode="dev")


@router.get("/me", responses=UNAUTHORIZED)
async def me(user: CurrentUser) -> UserOut:
    return UserOut.of(user)


@router.post("/refresh", responses=UNAUTHORIZED)
async def refresh(
    response: Response,
    session: Session,
    settings: AppSettings,
    key: SigningKey,
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE)] = None,
) -> UserOut:
    """Exchange the refresh cookie for new cookies; the old refresh token stops working."""
    if refresh_token is None:
        raise UnauthorizedError("Not signed in")
    rotated = await rotate_refresh_token(session, refresh_token, key, utcnow())
    # Committed also on failure: detecting a reused token revokes the user's tokens.
    await session.commit()
    if rotated is None:
        raise UnauthorizedError("The session has expired or is not valid")
    user_id, tokens = rotated
    user = await UserRepository(session).get(user_id)
    assert user is not None  # the foreign key cascades, so the token would be gone
    set_session_cookies(response, tokens, secure=settings.environment == "production")
    return UserOut.of(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    response: Response,
    session: Session,
    settings: AppSettings,
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE)] = None,
) -> None:
    """Revoke the refresh token and clear both cookies.

    Needs only the refresh cookie, so logging out works after the access
    token has expired, and it always succeeds.
    """
    if refresh_token is not None:
        await revoke_refresh_token(session, refresh_token, utcnow())
        await session.commit()
    clear_session_cookies(response, secure=settings.environment == "production")


@dev_router.post("/login", responses=UNAUTHORIZED)
async def dev_login(
    body: LoginRequest, response: Response, session: Session, settings: AppSettings, key: SigningKey
) -> UserOut:
    users = UserRepository(session)
    user = await users.get_by_email(body.email)
    # A Google account has no password, so it fails here like a wrong password.
    password_hash = user.password_hash if user is not None else None
    # Checked before looking at `user`: an unknown email must take as long as a wrong password.
    password_valid = await verify_password_async(password_hash, body.password)
    if user is None or not password_valid:
        raise InvalidCredentialsError("The email or password is not correct")
    assert password_hash is not None
    if needs_rehash(password_hash):
        user.password_hash = await hash_password_async(body.password)
    tokens = await issue_tokens(session, user.id, key, utcnow())
    await session.commit()
    set_session_cookies(response, tokens, secure=settings.environment == "production")
    return UserOut.of(user)


@dev_router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    responses={409: {"model": Problem, "description": "The email is already registered"}},
)
async def dev_register(
    body: RegisterRequest,
    response: Response,
    session: Session,
    settings: AppSettings,
    key: SigningKey,
) -> UserOut:
    """Create a local account and sign it in."""
    user = User(
        email=body.email,
        display_name=body.display_name,
        auth_provider=DEV_PROVIDER,
        password_hash=await hash_password_async(body.password),
    )
    try:
        await UserRepository(session).add(user)
    except IntegrityError as exc:
        raise EmailTakenError("This email is already registered") from exc
    tokens = await issue_tokens(session, user.id, key, utcnow())
    await session.commit()
    set_session_cookies(response, tokens, secure=settings.environment == "production")
    return UserOut.of(user)

"""Session tokens (TDD §8): a short-lived JWT access token and a rotating refresh token.

The access token is a signed JWT (HS256 with JWT_SECRET_KEY) that the API
checks without a database lookup, so it lives only 15 minutes. The refresh
token is an opaque random string; the database keeps its SHA-256 (migration
0003), which is what makes logout and rotation possible.

Every refresh token is used once. Presenting one that was already rotated
means it was copied, so all of the user's refresh tokens are revoked, unless
it was rotated within the last few seconds, which is two browser tabs
refreshing at the same time rather than theft.
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

import jwt
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import RefreshToken
from app.db.repositories import RefreshTokenRepository

ACCESS_TOKEN_TTL = timedelta(minutes=15)
REFRESH_TOKEN_TTL = timedelta(days=7)
REUSE_GRACE = timedelta(seconds=30)

ALGORITHM = "HS256"
ISSUER = "citeguard"
ACCESS_TOKEN_TYPE = "access"


class InvalidAccessTokenError(Exception):
    """The access token is missing a claim, expired, forged or not an access token."""


@dataclass(frozen=True)
class IssuedTokens:
    access_token: str
    refresh_token: str
    refresh_expires_at: datetime


def create_access_token(user_id: UUID, key: str, now: datetime) -> str:
    claims = {
        "iss": ISSUER,
        "sub": str(user_id),
        "typ": ACCESS_TOKEN_TYPE,
        "iat": now,
        "exp": now + ACCESS_TOKEN_TTL,
    }
    return jwt.encode(claims, key, algorithm=ALGORITHM)


def decode_access_token(token: str, key: str) -> UUID:
    """Return the user ID of a valid access token."""
    try:
        claims = jwt.decode(
            token,
            key,
            # A fixed list: the token's own header never chooses the algorithm.
            algorithms=[ALGORITHM],
            issuer=ISSUER,
            options={"require": ["iss", "sub", "typ", "iat", "exp"]},
        )
        if claims["typ"] != ACCESS_TOKEN_TYPE:
            raise InvalidAccessTokenError("not an access token")
        return UUID(claims["sub"])
    except (jwt.InvalidTokenError, ValueError) as exc:
        raise InvalidAccessTokenError(str(exc)) from exc


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def issue_tokens(
    session: AsyncSession, user_id: UUID, key: str, now: datetime
) -> IssuedTokens:
    """Create an access token and store a new refresh token, in the caller's transaction.

    Locks the user until that transaction ends, like every other token change.
    """
    refresh_token = secrets.token_urlsafe(32)
    expires_at = now + REFRESH_TOKEN_TTL
    repository = RefreshTokenRepository(session)
    await repository.lock_user(user_id)
    await repository.add(
        RefreshToken(
            user_id=user_id, token_hash=hash_refresh_token(refresh_token), expires_at=expires_at
        )
    )
    return IssuedTokens(create_access_token(user_id, key, now), refresh_token, expires_at)


async def rotate_refresh_token(
    session: AsyncSession, refresh_token: str, key: str, now: datetime
) -> tuple[UUID, IssuedTokens] | None:
    """Exchange a refresh token for a new pair, or return None if it is not valid.

    Returns instead of raising, because detecting reuse writes to the
    database: the caller commits the transaction first and then answers 401.
    """
    repository = RefreshTokenRepository(session)
    row = await _lock(repository, refresh_token)
    if row is None:
        return None
    # Before the expiry check: a replayed token was copied, however old it is.
    if row.revoked_at is not None:
        # The grace covers a second tab that sent the same token just before the
        # rotation committed; a token revoked by logout or reuse gets none.
        rotated_just_now = row.revoke_reason == "rotated" and now - row.revoked_at <= REUSE_GRACE
        if not rotated_just_now:
            await repository.revoke_all_for_user(row.user_id, now)
        return None
    if row.expires_at <= now:
        return None
    row.revoked_at = now
    row.revoke_reason = "rotated"
    return row.user_id, await issue_tokens(session, row.user_id, key, now)


async def revoke_refresh_token(session: AsyncSession, refresh_token: str, now: datetime) -> None:
    """Logout. An unknown or already revoked token is not an error."""
    row = await _lock(RefreshTokenRepository(session), refresh_token)
    if row is not None and row.revoked_at is None:
        row.revoked_at = now
        row.revoke_reason = "logout"


async def _lock(repository: RefreshTokenRepository, refresh_token: str) -> RefreshToken | None:
    """Find the token and lock its user, so one user's token changes run one at a time."""
    token_hash = hash_refresh_token(refresh_token)
    row = await repository.get_by_hash(token_hash)
    if row is None:
        return None
    await repository.lock_user(row.user_id)
    return await repository.get_by_hash_for_update(token_hash)

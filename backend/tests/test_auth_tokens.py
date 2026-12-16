"""Password hashing, access tokens and refresh-token rotation (W1-09, TDD §8)."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
from argon2 import PasswordHasher
from sqlalchemy import select
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.auth.passwords import (
    hash_password,
    needs_rehash,
    verify_password,
    verify_password_async,
)
from app.auth.tokens import (
    ACCESS_TOKEN_TTL,
    REFRESH_TOKEN_TTL,
    REUSE_GRACE,
    InvalidAccessTokenError,
    IssuedTokens,
    create_access_token,
    decode_access_token,
    hash_refresh_token,
    issue_tokens,
    revoke_refresh_token,
    rotate_refresh_token,
)
from app.db.base import generate_uuidv7
from app.db.models import RefreshToken, User

KEY = "k" * 32
# A fixed clock for the database tests; tokens issued at it are long expired.
NOW = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)


def _subject(access_token: str) -> str:
    """The user of an access token issued at NOW, ignoring its expiry."""
    claims = jwt.decode(
        access_token,
        KEY,
        algorithms=["HS256"],
        options={"verify_exp": False, "verify_iat": False},
    )
    return str(claims["sub"])


# --- passwords ---------------------------------------------------------------


def test_password_hash_is_argon2id_and_verifies() -> None:
    password_hash = hash_password("correct horse")
    assert password_hash.startswith("$argon2id$")
    assert verify_password(password_hash, "correct horse")
    assert not verify_password(password_hash, "wrong horse")
    assert not verify_password("not a hash", "correct horse")
    assert not needs_rehash(password_hash)
    weaker = PasswordHasher(time_cost=1).hash("correct horse")
    assert needs_rehash(weaker)


def test_missing_user_still_costs_a_hash_and_fails() -> None:
    assert asyncio.run(verify_password_async(None, "anything")) is False


# --- access tokens -------------------------------------------------------------


def test_access_token_round_trip() -> None:
    user_id = generate_uuidv7()
    token = create_access_token(user_id, KEY, datetime.now(UTC))
    assert decode_access_token(token, KEY) == user_id
    claims = jwt.decode(token, KEY, algorithms=["HS256"], issuer="citeguard")
    assert claims["exp"] - claims["iat"] == ACCESS_TOKEN_TTL.total_seconds()


def _forge(claims: dict[str, Any], key: str = KEY, algorithm: str = "HS256") -> str:
    now = datetime.now(UTC)
    base = {"iss": "citeguard", "sub": str(generate_uuidv7()), "typ": "access", "iat": now}
    return jwt.encode({**base, "exp": now + timedelta(minutes=1), **claims}, key, algorithm)


@pytest.mark.parametrize(
    "token",
    [
        pytest.param(create_access_token(generate_uuidv7(), KEY, NOW), id="expired"),
        pytest.param(_forge({}, key="x" * 32), id="other key"),
        pytest.param(_forge({"typ": "refresh"}), id="wrong type"),
        pytest.param(_forge({"iss": "someone"}), id="wrong issuer"),
        pytest.param(_forge({"sub": "not-a-uuid"}), id="bad subject"),
        pytest.param(_forge({}, key="", algorithm="none"), id="unsigned"),
        pytest.param("not.a.token", id="garbage"),
    ],
)
def test_invalid_access_tokens_are_rejected(token: str) -> None:
    with pytest.raises(InvalidAccessTokenError):
        decode_access_token(token, KEY)


def test_access_token_without_type_is_rejected() -> None:
    now = datetime.now(UTC)
    claims = {"iss": "citeguard", "sub": str(generate_uuidv7()), "iat": now}
    token = jwt.encode({**claims, "exp": now + timedelta(minutes=1)}, KEY, "HS256")
    with pytest.raises(InvalidAccessTokenError):
        decode_access_token(token, KEY)


# --- refresh tokens (PostgreSQL) -----------------------------------------------------


def _run(url: URL, test: Callable[[async_sessionmaker[AsyncSession]], Awaitable[None]]) -> None:
    async def run() -> None:
        engine = create_async_engine(url)
        try:
            await test(async_sessionmaker(engine, expire_on_commit=False))
        finally:
            await engine.dispose()

    asyncio.run(run())


async def _user_with_tokens(
    sessions: async_sessionmaker[AsyncSession],
) -> tuple[User, IssuedTokens]:
    async with sessions.begin() as session:
        user = User(email="reader@example.org", auth_provider="dev_local", password_hash="h")
        session.add(user)
        await session.flush()
        return user, await issue_tokens(session, user.id, KEY, NOW)


async def _rotate(
    sessions: async_sessionmaker[AsyncSession], token: str, now: datetime
) -> IssuedTokens | None:
    async with sessions.begin() as session:
        result = await rotate_refresh_token(session, token, KEY, now)
        return None if result is None else result[1]


async def _active(sessions: async_sessionmaker[AsyncSession]) -> int:
    async with sessions() as session:
        rows = await session.scalars(select(RefreshToken).where(RefreshToken.revoked_at.is_(None)))
        return len(rows.all())


def test_issued_refresh_token_is_stored_as_hash_only(migrated: URL) -> None:
    async def test(sessions: async_sessionmaker[AsyncSession]) -> None:
        user, tokens = await _user_with_tokens(sessions)
        assert _subject(tokens.access_token) == str(user.id)
        async with sessions() as session:
            (row,) = (await session.scalars(select(RefreshToken))).all()
        assert row.token_hash == hash_refresh_token(tokens.refresh_token)
        assert tokens.refresh_token not in row.token_hash
        assert row.user_id == user.id
        assert row.expires_at == NOW + REFRESH_TOKEN_TTL == tokens.refresh_expires_at

    _run(migrated, test)


def test_rotation_issues_a_new_pair_and_retires_the_old_token(migrated: URL) -> None:
    async def test(sessions: async_sessionmaker[AsyncSession]) -> None:
        user, first = await _user_with_tokens(sessions)
        second = await _rotate(sessions, first.refresh_token, NOW + timedelta(minutes=20))
        assert second is not None and second.refresh_token != first.refresh_token
        assert _subject(second.access_token) == str(user.id)
        assert await _active(sessions) == 1
        third = await _rotate(sessions, second.refresh_token, NOW + timedelta(minutes=40))
        assert third is not None

    _run(migrated, test)


def test_reusing_a_rotated_token_revokes_every_token_of_the_user(migrated: URL) -> None:
    async def test(sessions: async_sessionmaker[AsyncSession]) -> None:
        _, first = await _user_with_tokens(sessions)
        second = await _rotate(sessions, first.refresh_token, NOW)
        assert second is not None
        later = NOW + REUSE_GRACE + timedelta(seconds=1)
        assert await _rotate(sessions, first.refresh_token, later) is None
        assert await _active(sessions) == 0
        assert await _rotate(sessions, second.refresh_token, later) is None

    _run(migrated, test)


def test_concurrent_refresh_within_grace_keeps_the_new_token(migrated: URL) -> None:
    async def test(sessions: async_sessionmaker[AsyncSession]) -> None:
        _, first = await _user_with_tokens(sessions)
        second = await _rotate(sessions, first.refresh_token, NOW)
        assert second is not None
        assert await _rotate(sessions, first.refresh_token, NOW + REUSE_GRACE) is None
        assert await _active(sessions) == 1
        assert await _rotate(sessions, second.refresh_token, NOW + REUSE_GRACE) is not None

    _run(migrated, test)


def test_expired_unknown_and_revoked_tokens_are_refused(migrated: URL) -> None:
    async def test(sessions: async_sessionmaker[AsyncSession]) -> None:
        _, tokens = await _user_with_tokens(sessions)
        assert await _rotate(sessions, "unknown", NOW) is None
        assert await _rotate(sessions, tokens.refresh_token, NOW + REFRESH_TOKEN_TTL) is None
        async with sessions.begin() as session:
            await revoke_refresh_token(session, tokens.refresh_token, NOW)
            await revoke_refresh_token(session, "unknown", NOW)
        assert await _active(sessions) == 0
        assert await _rotate(sessions, tokens.refresh_token, NOW) is None

    _run(migrated, test)


def test_replaying_a_logged_out_token_revokes_every_token(migrated: URL) -> None:
    # The grace is for a rotation only: after logout no tab should still send the token.
    async def test(sessions: async_sessionmaker[AsyncSession]) -> None:
        user, first = await _user_with_tokens(sessions)
        async with sessions.begin() as session:
            other = await issue_tokens(session, user.id, KEY, NOW)
            await revoke_refresh_token(session, first.refresh_token, NOW)
        assert await _active(sessions) == 1
        assert await _rotate(sessions, first.refresh_token, NOW + timedelta(seconds=1)) is None
        assert await _active(sessions) == 0
        assert await _rotate(sessions, other.refresh_token, NOW) is None

    _run(migrated, test)


def test_reuse_detection_waits_for_a_concurrent_rotation(migrated: URL) -> None:
    """A stolen token replayed while the user's other token is being rotated.

    The revocation must also catch the token that the rotation inserts, so it
    has to wait until the rotation commits.
    """

    async def test(sessions: async_sessionmaker[AsyncSession]) -> None:
        user, stolen = await _user_with_tokens(sessions)
        async with sessions.begin() as session:
            current = await issue_tokens(session, user.id, KEY, NOW)
        assert await _rotate(sessions, stolen.refresh_token, NOW) is not None
        later = NOW + REUSE_GRACE + timedelta(seconds=1)

        async with sessions() as rotating:
            assert await rotate_refresh_token(rotating, current.refresh_token, KEY, later)
            # The rotation holds its locks; the replay starts now and must block.
            replay = asyncio.create_task(_rotate(sessions, stolen.refresh_token, later))
            await asyncio.sleep(0.5)
            assert not replay.done()
            await rotating.commit()
        assert await replay is None
        assert await _active(sessions) == 0

    _run(migrated, test)


def test_reuse_detection_waits_for_a_concurrent_login(migrated: URL) -> None:
    """A login inserts a token too, so it takes the same lock as a rotation."""

    async def test(sessions: async_sessionmaker[AsyncSession]) -> None:
        user, stolen = await _user_with_tokens(sessions)
        assert await _rotate(sessions, stolen.refresh_token, NOW) is not None
        later = NOW + REUSE_GRACE + timedelta(seconds=1)

        async with sessions() as login:
            await issue_tokens(login, user.id, KEY, later)
            replay = asyncio.create_task(_rotate(sessions, stolen.refresh_token, later))
            await asyncio.sleep(0.5)
            assert not replay.done()
            await login.commit()
        assert await replay is None
        assert await _active(sessions) == 0

    _run(migrated, test)


@pytest.mark.parametrize("revoked_by", ["rotation", "logout"])
def test_replaying_a_revoked_token_after_its_expiry_revokes_every_token(
    migrated: URL, revoked_by: str
) -> None:
    async def test(sessions: async_sessionmaker[AsyncSession]) -> None:
        user, stolen = await _user_with_tokens(sessions)
        if revoked_by == "rotation":
            assert await _rotate(sessions, stolen.refresh_token, NOW) is not None
        else:
            async with sessions.begin() as session:
                await revoke_refresh_token(session, stolen.refresh_token, NOW)
        expired = NOW + REFRESH_TOKEN_TTL + timedelta(days=1)
        async with sessions.begin() as session:
            await issue_tokens(session, user.id, KEY, expired)
        assert await _rotate(sessions, stolen.refresh_token, expired) is None
        assert await _active(sessions) == 0

    _run(migrated, test)


def test_expired_token_that_was_never_revoked_leaves_other_sessions_alone(migrated: URL) -> None:
    async def test(sessions: async_sessionmaker[AsyncSession]) -> None:
        user, old = await _user_with_tokens(sessions)
        expired = NOW + REFRESH_TOKEN_TTL
        async with sessions.begin() as session:
            current = await issue_tokens(session, user.id, KEY, expired)
        assert await _rotate(sessions, old.refresh_token, expired) is None
        assert await _rotate(sessions, current.refresh_token, expired) is not None

    _run(migrated, test)

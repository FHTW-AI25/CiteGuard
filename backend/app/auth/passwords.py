"""Argon2id password hashing for AUTH_MODE=dev (TDD §8).

The parameters are argon2-cffi's defaults, the RFC 9106 low-memory profile
(3 passes, 64 MiB, 4 lanes); they are stored in each hash, so they can be
raised later and old hashes are upgraded at the next login (`needs_rehash`).

Hashing takes tens of milliseconds of CPU, so the async variants run it in a
worker thread instead of blocking the event loop.
"""

from functools import cache

from anyio import to_thread
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


@cache
def _dummy_hash() -> str:
    return _hasher.hash("no such user")


async def hash_password_async(password: str) -> str:
    return await to_thread.run_sync(hash_password, password)


async def verify_password_async(password_hash: str | None, password: str) -> bool:
    """Verify, also when there is no user: comparing against a dummy hash
    takes as long as a real check, so the response time does not reveal
    whether an email address is registered."""
    if password_hash is None:
        await to_thread.run_sync(lambda: verify_password(_dummy_hash(), password))
        return False
    return await to_thread.run_sync(verify_password, password_hash, password)

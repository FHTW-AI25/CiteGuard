"""Shared fixtures, including temporary PostgreSQL 18 databases (CONTRIBUTING.md, "Tests").

Each database test gets its own database on the server that ``DATABASE_URL``
points at (by default the compose PostgreSQL on 127.0.0.1:15432), so the
development database is never touched. Without a reachable server the tests
are skipped locally and fail in CI.
"""

import asyncio
import os
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import URL

from app.db.url import database_url
from app.settings import Settings

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


@pytest.fixture(autouse=True)
def clean_settings_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's shell environment out of the settings tests."""
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


async def _execute(url: URL, statement: str) -> None:
    # asyncpg takes a plain postgresql:// DSN without the driver suffix.
    conn = await asyncpg.connect(
        url.set(drivername="postgresql").render_as_string(hide_password=False)
    )
    try:
        await conn.execute(statement)
    finally:
        await conn.close()


@pytest.fixture(scope="session")
def server_url() -> URL:
    url = database_url()
    try:
        asyncio.run(_execute(url, "SELECT 1"))
    except (OSError, asyncpg.PostgresError):
        message = f"PostgreSQL not reachable at {url.host}:{url.port}"
        if os.environ.get("CI"):
            pytest.fail(message)
        pytest.skip(f"{message}; start it with `docker compose up -d --wait postgres`")
    return url


@pytest.fixture
def make_database(server_url: URL) -> Iterator[Callable[[], URL]]:
    """Create temporary databases and drop them after the test."""
    created: list[str] = []

    def make() -> URL:
        name = f"citeguard_test_{uuid.uuid4().hex[:12]}"
        asyncio.run(_execute(server_url, f'CREATE DATABASE "{name}"'))
        created.append(name)
        return server_url.set(database=name)

    yield make

    for name in reversed(created):
        asyncio.run(_execute(server_url, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


@pytest.fixture
def migrated(make_database: Callable[[], URL]) -> URL:
    """A temporary database at the head migration."""
    url = make_database()
    config = Config(str(ALEMBIC_INI))
    config.attributes["configure_logger"] = False
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("DATABASE_URL", url.render_as_string(hide_password=False))
        command.upgrade(config, "head")
    return url

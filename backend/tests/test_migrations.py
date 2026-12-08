"""Migrations against a real PostgreSQL 18 (CONTRIBUTING.md, "Tests").

Each test gets its own temporary database on the server that ``DATABASE_URL``
points at (by default the compose PostgreSQL on 127.0.0.1:15432), so the
development database is never touched. Without a reachable server the tests
are skipped locally and fail in CI.
"""

import asyncio
import os
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import URL

from app.db.url import database_url, lightrag_password

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


def _dsn(url: URL) -> str:
    """asyncpg takes a plain ``postgresql://`` DSN without the driver suffix."""
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


async def _fetch(url: URL, query: str, *args: Any) -> list[asyncpg.Record]:
    conn = await asyncpg.connect(_dsn(url))
    try:
        return await conn.fetch(query, *args)
    finally:
        await conn.close()


async def _execute(url: URL, *statements: str) -> None:
    conn = await asyncpg.connect(_dsn(url))
    try:
        for statement in statements:
            await conn.execute(statement)
    finally:
        await conn.close()


def _server_reachable(url: URL) -> bool:
    try:
        asyncio.run(_fetch(url, "SELECT 1"))
    except (OSError, asyncpg.PostgresError):
        return False
    return True


@pytest.fixture(scope="module")
def server_url() -> URL:
    url = database_url()
    if not _server_reachable(url):
        message = f"PostgreSQL not reachable at {url.host}:{url.port}"
        if os.environ.get("CI"):
            pytest.fail(message)
        pytest.skip(f"{message}; start it with `docker compose up -d --wait postgres`")
    return url


@pytest.fixture
def make_database(server_url: URL) -> Iterator[Any]:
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


def _alembic(url: URL, action: str, target: str) -> None:
    config = Config(str(ALEMBIC_INI))
    config.attributes["configure_logger"] = False
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("DATABASE_URL", url.render_as_string(hide_password=False))
        getattr(command, action)(config, target)


def _lightrag_url(url: URL) -> URL:
    return url.set(username="citeguard_lightrag", password=lightrag_password())


def test_upgrade_creates_extension_schemas_and_role(make_database: Any) -> None:
    url = make_database()
    _alembic(url, "upgrade", "head")

    extensions = asyncio.run(_fetch(url, "SELECT extname FROM pg_extension"))
    assert "vector" in {r["extname"] for r in extensions}

    schemas = asyncio.run(
        _fetch(
            url,
            "SELECT nspname, pg_get_userbyid(nspowner) AS owner FROM pg_namespace"
            " WHERE nspname IN ('adk_sessions', 'lightrag')",
        )
    )
    owners = {r["nspname"]: r["owner"] for r in schemas}
    assert set(owners) == {"adk_sessions", "lightrag"}
    assert owners["lightrag"] == "citeguard_lightrag"

    (role,) = asyncio.run(
        _fetch(
            url,
            "SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolconfig"
            " FROM pg_roles WHERE rolname = 'citeguard_lightrag'",
        )
    )
    assert role["rolcanlogin"]
    assert not (role["rolsuper"] or role["rolcreatedb"] or role["rolcreaterole"])
    assert "search_path=lightrag, public" in role["rolconfig"]

    (row,) = asyncio.run(_fetch(url, "SELECT uuidv7() AS id"))
    assert row["id"].version == 7


def test_lightrag_role_writes_to_its_own_schema_only(make_database: Any) -> None:
    url = make_database()
    _alembic(url, "upgrade", "head")
    lightrag = _lightrag_url(url)

    # Unqualified names resolve to the lightrag schema, and the vector type
    # from public resolves as well.
    asyncio.run(_execute(lightrag, "CREATE TABLE probe (id int, embedding vector(3))"))
    (row,) = asyncio.run(
        _fetch(url, "SELECT table_schema FROM information_schema.tables WHERE table_name = 'probe'")
    )
    assert row["table_schema"] == "lightrag"

    asyncio.run(_execute(url, "CREATE TABLE public.app_probe (id int)"))
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        asyncio.run(_execute(lightrag, "CREATE TABLE public.intruder (id int)"))
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        asyncio.run(_fetch(lightrag, "SELECT * FROM public.app_probe"))


def test_downgrade_removes_everything_and_upgrade_runs_again(make_database: Any) -> None:
    url = make_database()
    _alembic(url, "upgrade", "head")
    asyncio.run(_execute(_lightrag_url(url), "CREATE TABLE probe (id int)"))

    _alembic(url, "downgrade", "base")

    leftovers = asyncio.run(
        _fetch(
            url,
            "SELECT nspname FROM pg_namespace WHERE nspname IN ('adk_sessions', 'lightrag')"
            " UNION ALL SELECT extname FROM pg_extension WHERE extname = 'vector'",
        )
    )
    assert leftovers == []

    _alembic(url, "upgrade", "head")
    (row,) = asyncio.run(
        _fetch(url, "SELECT count(*) AS n FROM pg_extension WHERE extname = 'vector'")
    )
    assert row["n"] == 1


def test_downgrade_keeps_role_used_by_another_database(make_database: Any) -> None:
    other = make_database()
    _alembic(other, "upgrade", "head")
    url = make_database()
    _alembic(url, "upgrade", "head")

    _alembic(url, "downgrade", "base")

    # The other database still has its lightrag schema, owned by the role,
    # and the role can still log in there.
    asyncio.run(_execute(_lightrag_url(other), "CREATE TABLE probe (id int)"))

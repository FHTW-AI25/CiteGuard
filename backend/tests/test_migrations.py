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
from sqlalchemy import CheckConstraint
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base, generate_uuidv7
from app.db.models import (
    AuditRun,
    AuthorMemory,
    ClaimAudit,
    Paper,
    PaperChunk,
    Project,
    RevisionPatch,
    ThesisFile,
    User,
    VerifiedClaimCache,
)
from app.db.repositories import (
    PaperRepository,
    ProjectRepository,
    Repository,
    UserRepository,
    VerifiedClaimCacheRepository,
)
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


def _alembic(url: URL, action: str, *args: str) -> None:
    config = Config(str(ALEMBIC_INI))
    config.attributes["configure_logger"] = False
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("DATABASE_URL", url.render_as_string(hide_password=False))
        getattr(command, action)(config, *args)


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


# --- 0002: application tables ------------------------------------------------

APP_TABLES = {
    "users",
    "projects",
    "thesis_files",
    "papers",
    "paper_chunks",
    "audit_runs",
    "claim_audits",
    "revision_patches",
    "verified_claim_cache",
    "author_memories",
}

SHA_A = "a" * 64
SHA_B = "b" * 64


def _vector(value: float = 0.1, dimensions: int = 1024) -> str:
    """A pgvector literal; cast with ``::vector`` in the query."""
    return "[" + ",".join([str(value)] * dimensions) + "]"


async def _seed(conn: asyncpg.Connection) -> dict[str, uuid.UUID]:
    """Insert one row into every application table, relying on server defaults for ids."""
    ids: dict[str, uuid.UUID] = {}
    ids["user"] = await conn.fetchval(
        "INSERT INTO users (email, auth_provider, password_hash)"
        " VALUES ('a@example.org', 'dev_local', 'argon2-hash') RETURNING id"
    )
    ids["project"] = await conn.fetchval(
        "INSERT INTO projects (owner_id, title, lightrag_workspace)"
        " VALUES ($1, 'Thesis', 'ws-1') RETURNING id",
        ids["user"],
    )
    ids["file"] = await conn.fetchval(
        "INSERT INTO thesis_files (project_id, relative_path, file_sha256, content_type)"
        " VALUES ($1, 'chapters/related.tex', $2, 'tex') RETURNING id",
        ids["project"],
        SHA_A,
    )
    ids["paper"] = await conn.fetchval(
        "INSERT INTO papers (project_id, cite_key, doc_sha256) VALUES ($1, 'smith2020', $2)"
        " RETURNING id",
        ids["project"],
        SHA_B,
    )
    ids["chunk"] = await conn.fetchval(
        "INSERT INTO paper_chunks (paper_id, page_number, chunk_index, content, embedding)"
        " VALUES ($1, 4, 0, 'Accuracy reached 91.8% on ImageNet.', $2::vector) RETURNING id",
        ids["paper"],
        _vector(),
    )
    ids["run"] = await conn.fetchval(
        "INSERT INTO audit_runs (project_id, triggered_by, thesis_file_id)"
        " VALUES ($1, $2, $3) RETURNING id",
        ids["project"],
        ids["user"],
        ids["file"],
    )
    ids["claim"] = await conn.fetchval(
        "INSERT INTO claim_audits (audit_run_id, claim_text, claim_fingerprint, cite_key,"
        " line_start, line_end, status, exact_source_quote, page_number, confidence,"
        " verdict_payload)"
        " VALUES ($1, 'Accuracy is 94.2%.', $2, 'smith2020', 12, 12, 'CONTRADICTED',"
        " 'Accuracy reached 91.8%', 4, 0.9, '{}') RETURNING id",
        ids["run"],
        SHA_A,
    )
    ids["patch"] = await conn.fetchval(
        "INSERT INTO revision_patches (claim_audit_id, unified_diff)"
        " VALUES ($1, '--- a') RETURNING id",
        ids["claim"],
    )
    ids["cache"] = await conn.fetchval(
        "INSERT INTO verified_claim_cache (project_id, claim_fingerprint, doc_sha256,"
        " cached_verdict) VALUES ($1, $2, $3, '{}') RETURNING id",
        ids["project"],
        SHA_A,
        SHA_B,
    )
    ids["memory"] = await conn.fetchval(
        "INSERT INTO author_memories (project_id, user_id, memory_type, content, embedding)"
        " VALUES ($1, $2, 'SUPPRESSION', 'Ignore claims in the abstract.', $3::vector)"
        " RETURNING id",
        ids["project"],
        ids["user"],
        _vector(),
    )
    return ids


@pytest.fixture
def migrated(make_database: Any) -> URL:
    url: URL = make_database()
    _alembic(url, "upgrade", "head")
    return url


def test_autogenerate_reports_no_drift(migrated: URL) -> None:
    asyncio.run(
        _execute(
            migrated,
            "CREATE TABLE adk_sessions.test_session (id uuid PRIMARY KEY)",
            "CREATE TABLE lightrag.test_storage (id uuid PRIMARY KEY)",
        )
    )
    _alembic(migrated, "check")
    # Alembic autogenerate does not compare standalone CHECK constraints.
    checks = asyncio.run(
        _fetch(
            migrated,
            "SELECT relation.relname AS table_name, constraint_row.conname AS constraint_name"
            " FROM pg_constraint AS constraint_row"
            " JOIN pg_class AS relation ON relation.oid = constraint_row.conrelid"
            " WHERE constraint_row.contype = 'c'"
            " AND relation.relnamespace = 'public'::regnamespace",
        )
    )
    assert {(row["table_name"], row["constraint_name"]) for row in checks} == {
        (table.name, constraint.name)
        for table in Base.metadata.tables.values()
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    }


def test_cache_upsert_handles_concurrent_claims(migrated: URL) -> None:
    async def run() -> None:
        engine = create_async_engine(migrated)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with sessions.begin() as session:
                user = await UserRepository(session).add(
                    User(email="cache@example.org", auth_provider="dev_local", password_hash="hash")
                )
                project = await ProjectRepository(session).add(
                    Project(owner_id=user.id, title="Cache test", lightrag_workspace=str(user.id))
                )

            async def write(status: str) -> None:
                async with sessions.begin() as session:
                    await VerifiedClaimCacheRepository(session).upsert(
                        VerifiedClaimCache(
                            project_id=project.id,
                            claim_fingerprint=SHA_A,
                            doc_sha256=SHA_B,
                            cached_verdict={"status": status},
                        )
                    )

            await asyncio.gather(write("first"), write("second"))
            async with sessions() as session:
                row = await VerifiedClaimCacheRepository(session).get_by_fingerprint(
                    project.id, SHA_A
                )
                assert row is not None
                assert row.cached_verdict["status"] in {"first", "second"}
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_model_round_trip(migrated: URL) -> None:
    async def run() -> None:
        engine = create_async_engine(migrated)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        embedding = [1.0, *([0.0] * 1023)]
        try:
            async with sessions.begin() as session:
                user = await UserRepository(session).add(
                    User(
                        email="reader@example.org", auth_provider="dev_local", password_hash="hash"
                    )
                )
                project = await ProjectRepository(session).add(
                    Project(owner_id=user.id, title="Thesis", lightrag_workspace=str(user.id))
                )
                thesis = await Repository(session, ThesisFile).add(
                    ThesisFile(
                        project_id=project.id,
                        relative_path="chapter.tex",
                        file_sha256=SHA_A,
                        content_type="tex",
                    )
                )
                paper = await PaperRepository(session).add(
                    Paper(project_id=project.id, doc_sha256=SHA_B, cite_key="smith2020")
                )
                chunk = await Repository(session, PaperChunk).add(
                    PaperChunk(
                        paper_id=paper.id,
                        page_number=1,
                        chunk_index=0,
                        content="Accuracy reached 91.8%",
                        embedding=embedding,
                    )
                )
                audit = await Repository(session, AuditRun).add(
                    AuditRun(project_id=project.id, triggered_by=user.id, thesis_file_id=thesis.id)
                )
                claim = await Repository(session, ClaimAudit).add(
                    ClaimAudit(
                        audit_run_id=audit.id,
                        claim_text="Accuracy was 94.2%",
                        claim_fingerprint=SHA_A,
                        cite_key="smith2020",
                        line_start=1,
                        line_end=2,
                        status="CONTRADICTED",
                        exact_source_quote="Accuracy reached 91.8%",
                        page_number=1,
                        confidence=0.75,
                        verdict_payload={"confidence": 0.75},
                    )
                )
                patch = await Repository(session, RevisionPatch).add(
                    RevisionPatch(claim_audit_id=claim.id, unified_diff="--- a")
                )
                cached = await VerifiedClaimCacheRepository(session).add(
                    VerifiedClaimCache(
                        project_id=project.id,
                        claim_fingerprint=SHA_A,
                        doc_sha256=SHA_B,
                        cached_verdict={"status": "CONTRADICTED"},
                    )
                )
                memory = await Repository(session, AuthorMemory).add(
                    AuthorMemory(
                        project_id=project.id,
                        user_id=user.id,
                        memory_type="SUPPRESSION",
                        content="Ignore claims in the abstract.",
                        embedding=embedding,
                    )
                )

            async with sessions() as session:
                for row in (
                    user,
                    project,
                    thesis,
                    paper,
                    chunk,
                    audit,
                    claim,
                    patch,
                    cached,
                    memory,
                ):
                    loaded = await Repository(session, type(row)).get(row.id)
                    assert loaded is not None
                    assert loaded.id.version == 7
                    assert loaded.created_at.utcoffset() is not None

                loaded_project = await ProjectRepository(session).get_owned(project.id, user.id)
                assert loaded_project is not None and loaded_project.settings == {}
                assert len(await ProjectRepository(session).list_owned(user.id)) == 1
                assert (
                    await ProjectRepository(session).get_owned(project.id, generate_uuidv7())
                    is None
                )

                loaded_paper = await PaperRepository(session).get_by_cite_key(
                    project.id, "smith2020"
                )
                assert loaded_paper is not None and loaded_paper.ingest_status == "PENDING"
                assert await PaperRepository(session).get_by_hash(project.id, SHA_B) is loaded_paper
                assert await PaperRepository(session).get_by_hash(generate_uuidv7(), SHA_B) is None
                assert await UserRepository(session).get_by_email(user.email) is await session.get(
                    User, user.id
                )

                loaded_chunk = await session.get(PaperChunk, chunk.id)
                assert loaded_chunk is not None and "'91.8'" in loaded_chunk.content_tsv
                assert list(loaded_chunk.embedding) == embedding
                loaded_memory = await session.get(AuthorMemory, memory.id)
                assert loaded_memory is not None and list(loaded_memory.embedding) == embedding
                loaded_audit = await session.get(AuditRun, audit.id)
                assert loaded_audit is not None and loaded_audit.status == "QUEUED"
                loaded_claim = await session.get(ClaimAudit, claim.id)
                assert loaded_claim is not None and loaded_claim.verdict_payload == {
                    "confidence": 0.75
                }
                loaded_patch = await session.get(RevisionPatch, patch.id)
                assert loaded_patch is not None and loaded_patch.candidate_citations == []
                loaded_cache = await VerifiedClaimCacheRepository(session).get_by_fingerprint(
                    project.id, SHA_A
                )
                assert loaded_cache is not None and loaded_cache.id == cached.id
                assert (
                    await VerifiedClaimCacheRepository(session).get_by_fingerprint(
                        generate_uuidv7(), SHA_A
                    )
                    is None
                )
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_repository_leaves_transaction_to_caller(migrated: URL) -> None:
    async def run() -> None:
        engine = create_async_engine(migrated)
        sessions = async_sessionmaker(engine)
        try:
            async with sessions() as session:
                repository = UserRepository(session)
                user = await repository.add(
                    User(email="google@example.org", auth_provider="google", external_sub="subject")
                )
                user_id = user.id
                assert await repository.get_by_external_sub("subject") is user
                await session.rollback()
                assert await repository.get(user_id) is None
                await repository.add(user)
                await session.commit()
                await repository.delete(user)
                await session.rollback()
                assert await repository.get(user_id) is not None
        finally:
            await engine.dispose()

    asyncio.run(run())


def _run(url: URL, body: Any) -> Any:
    """Run ``body(conn)`` on one connection to ``url``."""

    async def go() -> Any:
        conn = await asyncpg.connect(_dsn(url))
        try:
            return await body(conn)
        finally:
            await conn.close()

    return asyncio.run(go())


def test_every_table_has_uuidv7_id_and_created_at(migrated: URL) -> None:
    rows = asyncio.run(
        _fetch(
            migrated,
            "SELECT table_name, column_name, column_default, is_nullable"
            " FROM information_schema.columns"
            " WHERE table_schema = 'public' AND column_name IN ('id', 'created_at')",
        )
    )
    columns = {(r["table_name"], r["column_name"]): r for r in rows}
    tables = {table for table, _ in columns} - {"alembic_version"}
    assert tables == APP_TABLES
    for table in APP_TABLES:
        assert columns[(table, "id")]["column_default"] == "uuidv7()"
        assert columns[(table, "created_at")]["is_nullable"] == "NO"


def test_rows_get_v7_ids_and_deleting_the_user_cascades(migrated: URL) -> None:
    async def body(conn: asyncpg.Connection) -> None:
        ids = await _seed(conn)
        assert all(value.version == 7 for value in ids.values())

        tsv = await conn.fetchval("SELECT content_tsv::text FROM paper_chunks")
        assert "'91.8'" in tsv and "'imagenet'" in tsv

        await conn.execute("DELETE FROM users")
        for table in APP_TABLES:
            assert await conn.fetchval(f"SELECT count(*) FROM {table}") == 0

    _run(migrated, body)


@pytest.mark.parametrize(
    ("statement", "constraint"),
    [
        pytest.param(
            "UPDATE claim_audits SET exact_source_quote = NULL",
            "ck_claim_audits_grounding",
            id="verdict-without-quote",
        ),
        pytest.param(
            "UPDATE claim_audits SET status = 'SUPPORTED', page_number = NULL",
            "ck_claim_audits_grounding",
            id="verdict-without-page",
        ),
        pytest.param(
            "UPDATE claim_audits SET confidence = 1.5",
            "ck_claim_audits_confidence",
            id="confidence-above-one",
        ),
        pytest.param(
            "UPDATE claim_audits SET line_end = 11",
            "ck_claim_audits_lines",
            id="line-end-before-start",
        ),
        pytest.param(
            "UPDATE users SET password_hash = NULL",
            "ck_users_credentials",
            id="dev-user-without-password",
        ),
        pytest.param(
            "UPDATE users SET external_sub = 'google-sub'",
            "ck_users_credentials",
            id="dev-user-with-google-sub",
        ),
        pytest.param(
            "UPDATE papers SET doc_sha256 = 'not-a-hash'",
            "ck_papers_doc_sha256",
            id="malformed-doc-sha256",
        ),
        pytest.param(
            "UPDATE papers SET ingest_status = 'DONE'",
            "ck_papers_ingest_status",
            id="unknown-ingest-status",
        ),
        pytest.param(
            "INSERT INTO verified_claim_cache (project_id, claim_fingerprint, doc_sha256,"
            " cached_verdict) SELECT project_id, claim_fingerprint, doc_sha256, '{}'"
            " FROM verified_claim_cache",
            "uq_verified_claim_cache_project_id",
            id="duplicate-fingerprint-in-project",
        ),
        pytest.param(
            "INSERT INTO papers (project_id, cite_key, doc_sha256)"
            f" SELECT project_id, cite_key, '{'c' * 64}' FROM papers",
            "ix_papers_project_id_cite_key",
            id="duplicate-cite-key-in-project",
        ),
    ],
)
def test_constraints_reject_invalid_rows(migrated: URL, statement: str, constraint: str) -> None:
    async def body(conn: asyncpg.Connection) -> None:
        await _seed(conn)
        with pytest.raises(asyncpg.IntegrityConstraintViolationError) as error:
            await conn.execute(statement)
        assert error.value.as_dict().get("constraint_name") == constraint

    _run(migrated, body)


def test_not_found_verdict_needs_no_quote(migrated: URL) -> None:
    async def body(conn: asyncpg.Connection) -> None:
        await _seed(conn)
        await conn.execute(
            "UPDATE claim_audits SET status = 'NOT_FOUND', exact_source_quote = NULL,"
            " page_number = NULL, confidence = 0"
        )

    _run(migrated, body)


def test_embedding_dimension_is_enforced(migrated: URL) -> None:
    async def body(conn: asyncpg.Connection) -> None:
        await _seed(conn)
        with pytest.raises(asyncpg.DataError):
            await conn.execute("UPDATE paper_chunks SET embedding = $1::vector", _vector(0.1, 768))

    _run(migrated, body)


def test_vector_and_text_indexes(migrated: URL) -> None:
    rows = asyncio.run(
        _fetch(
            migrated,
            "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'"
            " AND indexname IN ('ix_paper_chunks_embedding', 'ix_author_memories_embedding',"
            " 'ix_paper_chunks_content_tsv')",
        )
    )
    definitions = {r["indexname"]: r["indexdef"] for r in rows}
    for name in ("ix_paper_chunks_embedding", "ix_author_memories_embedding"):
        assert "USING hnsw (embedding vector_cosine_ops)" in definitions[name]
    assert "USING gin (content_tsv)" in definitions["ix_paper_chunks_content_tsv"]


def test_lightrag_role_cannot_read_application_tables(migrated: URL) -> None:
    for table in sorted(APP_TABLES):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            asyncio.run(_fetch(_lightrag_url(migrated), f"SELECT * FROM public.{table}"))

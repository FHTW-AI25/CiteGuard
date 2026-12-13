"""application tables

TDD §6.1 and §6.3: the ten application tables in ``public``, their
constraints and indexes.

Conventions, so that the SQLAlchemy models (W1-06) can match this migration
without autogenerate drift:

- Every table has ``id uuid`` with ``DEFAULT uuidv7()`` and
  ``created_at timestamptz NOT NULL DEFAULT now()`` (``UUIDv7TimestampMixin``).
- Constraint and index names follow the naming convention of ``Base.metadata``
  in TDD §6.2 (``pk_<table>``, ``fk_<table>_<column>_<referred table>``,
  ``uq_<table>_<first column>``, ``ck_<table>_<name>``, ``ix_<table>_<column>``).
- Enumerations are ``text`` with a ``CHECK`` constraint rather than PostgreSQL
  enum types, so that adding a value is a one-line migration.
- Foreign keys cascade on delete: deleting a project removes everything that
  belongs to it, and deleting a user removes their projects.

Two columns go beyond the diagram in TDD §6.1: ``audit_runs.thesis_file_id``
and ``audit_runs.section_heading`` record what an audit run covered. Without
them a claim's ``line_start`` cannot be tied to a file, and the evaluation
joins on file and line number (EVALUATION.md).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import VECTOR
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# MODEL_EMBEDDING (bge-m3) has 1024 dimensions. Changing it needs a migration
# and re-embedding the corpus (TDD §6.3).
EMBEDDING_DIMENSIONS = 1024

# Lower-case hexadecimal SHA-256, as produced by hashlib.sha256().hexdigest().
SHA256_PATTERN = "'^[0-9a-f]{64}$'"


def _id() -> sa.Column[object]:
    return sa.Column("id", UUID(as_uuid=True), server_default=sa.text("uuidv7()"), nullable=False)


def _created_at() -> sa.Column[object]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def _fk(table: str, column: str, referred: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(
        column,
        UUID(as_uuid=True),
        sa.ForeignKey(f"{referred}.id", ondelete="CASCADE", name=f"fk_{table}_{column}_{referred}"),
        nullable=nullable,
    )


def _one_of(table: str, column: str, values: Sequence[str]) -> sa.CheckConstraint:
    allowed = ", ".join(f"'{v}'" for v in values)
    # op.f preserves the final name when Alembic loads the ORM naming convention.
    return sa.CheckConstraint(f"{column} IN ({allowed})", name=op.f(f"ck_{table}_{column}"))


def _hnsw_cosine(table: str) -> None:
    op.create_index(
        f"ix_{table}_embedding",
        table,
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def upgrade() -> None:
    op.create_table(
        "users",
        _id(),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("auth_provider", sa.Text(), nullable=False),
        # The OIDC "sub" claim of a Google account.
        sa.Column("external_sub", sa.Text(), nullable=True),
        # Argon2id hash; only dev_local accounts have one.
        sa.Column("password_hash", sa.Text(), nullable=True),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.UniqueConstraint("external_sub", name="uq_users_external_sub"),
        _one_of("users", "auth_provider", ["dev_local", "google"]),
        # Each provider has its credential, and only its credential.
        sa.CheckConstraint(
            "(auth_provider = 'dev_local' AND password_hash IS NOT NULL AND external_sub IS NULL)"
            " OR (auth_provider = 'google' AND external_sub IS NOT NULL AND password_hash IS NULL)",
            name=op.f("ck_users_credentials"),
        ),
    )

    op.create_table(
        "projects",
        _id(),
        _fk("projects", "owner_id", "users"),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("lightrag_workspace", sa.Text(), nullable=False),
        sa.Column("settings", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_projects"),
        sa.UniqueConstraint("lightrag_workspace", name="uq_projects_lightrag_workspace"),
    )
    op.create_index("ix_projects_owner_id", "projects", ["owner_id"])

    op.create_table(
        "thesis_files",
        _id(),
        _fk("thesis_files", "project_id", "projects"),
        sa.Column("relative_path", sa.Text(), nullable=False),
        sa.Column("file_sha256", sa.Text(), nullable=False),
        sa.Column("content_type", sa.Text(), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_thesis_files"),
        sa.UniqueConstraint("project_id", "relative_path", name="uq_thesis_files_project_id"),
        _one_of("thesis_files", "content_type", ["tex", "md", "bib"]),
        sa.CheckConstraint(
            f"file_sha256 ~ {SHA256_PATTERN}", name=op.f("ck_thesis_files_file_sha256")
        ),
    )

    op.create_table(
        "papers",
        _id(),
        _fk("papers", "project_id", "projects"),
        # Set once the paper is matched to a .bib entry.
        sa.Column("cite_key", sa.Text(), nullable=True),
        sa.Column("doc_sha256", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("pub_year", sa.Integer(), nullable=True),
        sa.Column("doi", sa.Text(), nullable=True),
        sa.Column("ingest_status", sa.Text(), server_default="PENDING", nullable=False),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_papers"),
        # The same PDF is stored once per project.
        sa.UniqueConstraint("project_id", "doc_sha256", name="uq_papers_project_id"),
        _one_of("papers", "ingest_status", ["PENDING", "INDEXED", "FAILED"]),
        sa.CheckConstraint(f"doc_sha256 ~ {SHA256_PATTERN}", name=op.f("ck_papers_doc_sha256")),
    )
    # A cite key names one paper per project; papers without one are allowed.
    op.create_index(
        "ix_papers_project_id_cite_key",
        "papers",
        ["project_id", "cite_key"],
        unique=True,
        postgresql_where=sa.text("cite_key IS NOT NULL"),
    )

    op.create_table(
        "paper_chunks",
        _id(),
        _fk("paper_chunks", "paper_id", "papers"),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", VECTOR(EMBEDDING_DIMENSIONS), nullable=False),
        # 'simple' keeps every token unstemmed: theses and papers may be in
        # English or German, and exact-number queries must match verbatim.
        sa.Column(
            "content_tsv",
            TSVECTOR(),
            sa.Computed("to_tsvector('simple', content)", persisted=True),
            nullable=False,
        ),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_paper_chunks"),
        sa.UniqueConstraint("paper_id", "chunk_index", name="uq_paper_chunks_paper_id"),
        sa.CheckConstraint("page_number >= 1", name=op.f("ck_paper_chunks_page_number")),
    )
    _hnsw_cosine("paper_chunks")
    op.create_index(
        "ix_paper_chunks_content_tsv", "paper_chunks", ["content_tsv"], postgresql_using="gin"
    )

    op.create_table(
        "audit_runs",
        _id(),
        _fk("audit_runs", "project_id", "projects"),
        _fk("audit_runs", "triggered_by", "users"),
        _fk("audit_runs", "thesis_file_id", "thesis_files"),
        # None audits the whole file.
        sa.Column("section_heading", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), server_default="QUEUED", nullable=False),
        sa.Column("otel_trace_id", sa.Text(), nullable=True),
        sa.Column("metrics_summary", JSONB(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_audit_runs"),
        _one_of("audit_runs", "status", ["QUEUED", "RUNNING", "COMPLETED", "FAILED"]),
    )
    op.create_index("ix_audit_runs_project_id", "audit_runs", ["project_id"])
    op.create_index("ix_audit_runs_thesis_file_id", "audit_runs", ["thesis_file_id"])

    op.create_table(
        "claim_audits",
        _id(),
        _fk("claim_audits", "audit_run_id", "audit_runs"),
        sa.Column("claim_text", sa.Text(), nullable=False),
        sa.Column("claim_fingerprint", sa.Text(), nullable=False),
        sa.Column("cite_key", sa.Text(), nullable=False),
        sa.Column("line_start", sa.Integer(), nullable=False),
        sa.Column("line_end", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("exact_source_quote", sa.Text(), nullable=True),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("numeric_mismatch", sa.Text(), nullable=True),
        sa.Column("cache_hit", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("verdict_payload", JSONB(), nullable=False),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_claim_audits"),
        _one_of(
            "claim_audits",
            "status",
            ["SUPPORTED", "PARTIALLY_SUPPORTED", "CONTRADICTED", "NOT_FOUND"],
        ),
        sa.CheckConstraint(
            f"claim_fingerprint ~ {SHA256_PATTERN}", name=op.f("ck_claim_audits_claim_fingerprint")
        ),
        sa.CheckConstraint(
            "line_start >= 1 AND line_end >= line_start", name=op.f("ck_claim_audits_lines")
        ),
        sa.CheckConstraint("page_number >= 1", name=op.f("ck_claim_audits_page_number")),
        sa.CheckConstraint("confidence BETWEEN 0 AND 1", name=op.f("ck_claim_audits_confidence")),
        # The grounding rule of ClaimVerificationVerdict (TDD §3.3), enforced
        # again in the database: every verdict except NOT_FOUND has a quote.
        sa.CheckConstraint(
            "status = 'NOT_FOUND' OR (exact_source_quote IS NOT NULL AND page_number IS NOT NULL)",
            name=op.f("ck_claim_audits_grounding"),
        ),
    )
    op.create_index("ix_claim_audits_audit_run_id", "claim_audits", ["audit_run_id"])

    op.create_table(
        "revision_patches",
        _id(),
        _fk("revision_patches", "claim_audit_id", "claim_audits"),
        sa.Column("unified_diff", sa.Text(), nullable=False),
        sa.Column(
            "candidate_citations", JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False
        ),
        sa.Column("review_state", sa.Text(), server_default="PENDING", nullable=False),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_revision_patches"),
        _one_of("revision_patches", "review_state", ["PENDING", "ACCEPTED", "DISMISSED"]),
    )
    op.create_index("ix_revision_patches_claim_audit_id", "revision_patches", ["claim_audit_id"])

    op.create_table(
        "verified_claim_cache",
        _id(),
        _fk("verified_claim_cache", "project_id", "projects"),
        # sha256(norm_claim || cite_key || doc_sha256)
        sa.Column("claim_fingerprint", sa.Text(), nullable=False),
        # Soft link to papers.doc_sha256, for invalidation when a paper changes.
        sa.Column("doc_sha256", sa.Text(), nullable=False),
        sa.Column("cached_verdict", JSONB(), nullable=False),
        sa.Column(
            "verified_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_verified_claim_cache"),
        sa.UniqueConstraint(
            "project_id", "claim_fingerprint", name="uq_verified_claim_cache_project_id"
        ),
        sa.CheckConstraint(
            f"claim_fingerprint ~ {SHA256_PATTERN}",
            name=op.f("ck_verified_claim_cache_claim_fingerprint"),
        ),
        sa.CheckConstraint(
            f"doc_sha256 ~ {SHA256_PATTERN}", name=op.f("ck_verified_claim_cache_doc_sha256")
        ),
    )
    op.create_index(
        "ix_verified_claim_cache_project_id_doc_sha256",
        "verified_claim_cache",
        ["project_id", "doc_sha256"],
    )

    op.create_table(
        "author_memories",
        _id(),
        _fk("author_memories", "project_id", "projects"),
        _fk("author_memories", "user_id", "users"),
        sa.Column("memory_type", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", VECTOR(EMBEDDING_DIMENSIONS), nullable=False),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_author_memories"),
        _one_of("author_memories", "memory_type", ["ADVISOR_RULE", "SUPPRESSION", "STYLE_PREF"]),
    )
    op.create_index("ix_author_memories_project_id", "author_memories", ["project_id"])
    _hnsw_cosine("author_memories")


def downgrade() -> None:
    for table in (
        "author_memories",
        "verified_claim_cache",
        "revision_patches",
        "claim_audits",
        "audit_runs",
        "paper_chunks",
        "papers",
        "thesis_files",
        "projects",
        "users",
    ):
        op.drop_table(table)

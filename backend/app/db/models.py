"""Mappings for the public application tables (migrations 0002 and 0003)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import (
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDv7TimestampMixin

EMBEDDING_DIMENSIONS = 1024
SHA256_PATTERN = "'^[0-9a-f]{64}$'"


class User(UUIDv7TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("auth_provider IN ('dev_local', 'google')", name="auth_provider"),
        CheckConstraint(
            "(auth_provider = 'dev_local' AND password_hash IS NOT NULL AND external_sub IS NULL)"
            " OR (auth_provider = 'google' AND external_sub IS NOT NULL AND password_hash IS NULL)",
            name="credentials",
        ),
    )

    email: Mapped[str] = mapped_column(Text, unique=True)
    display_name: Mapped[str | None] = mapped_column(Text)
    auth_provider: Mapped[str] = mapped_column(Text)
    external_sub: Mapped[str | None] = mapped_column(Text, unique=True)
    password_hash: Mapped[str | None] = mapped_column(Text)


class Project(UUIDv7TimestampMixin, Base):
    __tablename__ = "projects"

    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(Text)
    lightrag_workspace: Mapped[str] = mapped_column(Text, unique=True)
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))


class ThesisFile(UUIDv7TimestampMixin, Base):
    __tablename__ = "thesis_files"
    __table_args__ = (
        UniqueConstraint("project_id", "relative_path"),
        CheckConstraint("content_type IN ('tex', 'md', 'bib')", name="content_type"),
        CheckConstraint(f"file_sha256 ~ {SHA256_PATTERN}", name="file_sha256"),
    )

    project_id: Mapped[UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    relative_path: Mapped[str] = mapped_column(Text)
    file_sha256: Mapped[str] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Paper(UUIDv7TimestampMixin, Base):
    __tablename__ = "papers"
    __table_args__ = (
        UniqueConstraint("project_id", "doc_sha256"),
        CheckConstraint("ingest_status IN ('PENDING', 'INDEXED', 'FAILED')", name="ingest_status"),
        CheckConstraint(f"doc_sha256 ~ {SHA256_PATTERN}", name="doc_sha256"),
        Index(
            "ix_papers_project_id_cite_key",
            "project_id",
            "cite_key",
            unique=True,
            postgresql_where=text("cite_key IS NOT NULL"),
        ),
    )

    project_id: Mapped[UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    cite_key: Mapped[str | None] = mapped_column(Text)
    doc_sha256: Mapped[str] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    pub_year: Mapped[int | None]
    doi: Mapped[str | None] = mapped_column(Text)
    ingest_status: Mapped[str] = mapped_column(Text, server_default="PENDING")


class PaperChunk(UUIDv7TimestampMixin, Base):
    __tablename__ = "paper_chunks"
    __table_args__ = (
        UniqueConstraint("paper_id", "chunk_index"),
        CheckConstraint("page_number >= 1", name="page_number"),
        Index(
            "ix_paper_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_paper_chunks_content_tsv", "content_tsv", postgresql_using="gin"),
    )

    paper_id: Mapped[UUID] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"))
    page_number: Mapped[int]
    chunk_index: Mapped[int]
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(VECTOR(EMBEDDING_DIMENSIONS))
    content_tsv: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('simple'::regconfig, content)", persisted=True)
    )


class AuditRun(UUIDv7TimestampMixin, Base):
    __tablename__ = "audit_runs"
    __table_args__ = (
        CheckConstraint("status IN ('QUEUED', 'RUNNING', 'COMPLETED', 'FAILED')", name="status"),
    )

    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    triggered_by: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    thesis_file_id: Mapped[UUID] = mapped_column(
        ForeignKey("thesis_files.id", ondelete="CASCADE"), index=True
    )
    section_heading: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="QUEUED")
    otel_trace_id: Mapped[str | None] = mapped_column(Text)
    metrics_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ClaimAudit(UUIDv7TimestampMixin, Base):
    __tablename__ = "claim_audits"
    __table_args__ = (
        CheckConstraint(
            "status IN ('SUPPORTED', 'PARTIALLY_SUPPORTED', 'CONTRADICTED', 'NOT_FOUND')",
            name="status",
        ),
        CheckConstraint(f"claim_fingerprint ~ {SHA256_PATTERN}", name="claim_fingerprint"),
        CheckConstraint("line_start >= 1 AND line_end >= line_start", name="lines"),
        CheckConstraint("page_number >= 1", name="page_number"),
        CheckConstraint("confidence BETWEEN 0 AND 1", name="confidence"),
        CheckConstraint(
            "status = 'NOT_FOUND' OR (exact_source_quote IS NOT NULL AND page_number IS NOT NULL)",
            name="grounding",
        ),
    )

    audit_run_id: Mapped[UUID] = mapped_column(
        ForeignKey("audit_runs.id", ondelete="CASCADE"), index=True
    )
    claim_text: Mapped[str] = mapped_column(Text)
    claim_fingerprint: Mapped[str] = mapped_column(Text)
    cite_key: Mapped[str] = mapped_column(Text)
    line_start: Mapped[int]
    line_end: Mapped[int]
    status: Mapped[str] = mapped_column(Text)
    exact_source_quote: Mapped[str | None] = mapped_column(Text)
    page_number: Mapped[int | None]
    numeric_mismatch: Mapped[str | None] = mapped_column(Text)
    cache_hit: Mapped[bool] = mapped_column(server_default=false())
    confidence: Mapped[float]
    verdict_payload: Mapped[dict[str, Any]] = mapped_column(JSONB)


class RevisionPatch(UUIDv7TimestampMixin, Base):
    __tablename__ = "revision_patches"
    __table_args__ = (
        CheckConstraint(
            "review_state IN ('PENDING', 'ACCEPTED', 'DISMISSED')", name="review_state"
        ),
    )

    claim_audit_id: Mapped[UUID] = mapped_column(
        ForeignKey("claim_audits.id", ondelete="CASCADE"), index=True
    )
    unified_diff: Mapped[str] = mapped_column(Text)
    candidate_citations: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    review_state: Mapped[str] = mapped_column(Text, server_default="PENDING")


class VerifiedClaimCache(UUIDv7TimestampMixin, Base):
    __tablename__ = "verified_claim_cache"
    __table_args__ = (
        UniqueConstraint("project_id", "claim_fingerprint"),
        CheckConstraint(f"claim_fingerprint ~ {SHA256_PATTERN}", name="claim_fingerprint"),
        CheckConstraint(f"doc_sha256 ~ {SHA256_PATTERN}", name="doc_sha256"),
        Index("ix_verified_claim_cache_project_id_doc_sha256", "project_id", "doc_sha256"),
    )

    project_id: Mapped[UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    claim_fingerprint: Mapped[str] = mapped_column(Text)
    doc_sha256: Mapped[str] = mapped_column(Text)
    cached_verdict: Mapped[dict[str, Any]] = mapped_column(JSONB)
    verified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AuthorMemory(UUIDv7TimestampMixin, Base):
    __tablename__ = "author_memories"
    __table_args__ = (
        CheckConstraint(
            "memory_type IN ('ADVISOR_RULE', 'SUPPRESSION', 'STYLE_PREF')", name="memory_type"
        ),
        Index(
            "ix_author_memories_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    memory_type: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(VECTOR(EMBEDDING_DIMENSIONS))


class RefreshToken(UUIDv7TimestampMixin, Base):
    """A refresh token, stored as its SHA-256 only (migration 0003)."""

    __tablename__ = "refresh_tokens"
    __table_args__ = (
        CheckConstraint(f"token_hash ~ {SHA256_PATTERN}", name="token_hash"),
        CheckConstraint("revoke_reason IN ('rotated', 'logout', 'reuse')", name="revoke_reason"),
        CheckConstraint("(revoked_at IS NULL) = (revoke_reason IS NULL)", name="revocation"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoke_reason: Mapped[str | None] = mapped_column(Text)

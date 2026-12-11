"""Return types shared by MCP servers and their consumers."""

from typing import Literal

from pydantic import Field

from citeguard_contracts._base import LineSpan, WireModel
from citeguard_contracts.audit import EvidenceCitation


class RawSegment(LineSpan):
    text: str
    cite_keys: list[str]


class BibEntry(WireModel):
    cite_key: str
    title: str
    authors: list[str]
    year: int | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    doc_sha256: str | None = Field(default=None, min_length=64, max_length=64)


UnifiedDiff = str


class ChunkHit(EvidenceCitation):
    text: str
    rrf_score: float = Field(ge=0.0)


class GraphContext(WireModel):
    text: str


class PageText(WireModel):
    doc_sha256: str = Field(min_length=64, max_length=64)
    page_number: int = Field(ge=1)
    text: str


IndexStatus = Literal["INDEXED", "PROCESSING", "MISSING"]


class ExternalPaperRecord(WireModel):
    title: str
    authors: list[str]
    year: int | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    abstract: str | None = None
    open_access_pdf_url: str | None = None


class CandidateCitation(ExternalPaperRecord):
    citation_url: str | None = None

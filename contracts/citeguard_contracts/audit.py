"""Structured output from the claim extractor and faithfulness judge."""

from enum import StrEnum
from typing import Self

from pydantic import Field, model_validator

from citeguard_contracts._base import LineSpan, Sha256, WireModel


class ExtractedClaim(LineSpan):
    claim_text: str = Field(min_length=1)
    cite_keys: list[str] = Field(min_length=1)


class ExtractedClaimBatch(WireModel):
    file_path: str
    claims: list[ExtractedClaim]


class EntailmentStatus(StrEnum):
    SUPPORTED = "SUPPORTED"
    PARTIALLY_SUPPORTED = "PARTIALLY_SUPPORTED"
    CONTRADICTED = "CONTRADICTED"
    NOT_FOUND = "NOT_FOUND"


class EvidenceCitation(WireModel):
    doc_sha256: Sha256
    cite_key: str = Field(min_length=1, max_length=128)
    page_number: int = Field(ge=1)
    # Keep IDs as strings in the judge schema; the worker checks them against
    # trusted UUID v7 claim and chunk IDs before publishing a verdict.
    chunk_id: str = Field(description="UUID v7 of the matched chunk")


class ClaimVerificationVerdict(WireModel):
    # The worker must check this against the claim being judged before emission.
    claim_id: str = Field(description="UUID v7 of the thesis claim")
    cite_key: str = Field(description="Primary BibTeX key audited")
    status: EntailmentStatus = Field(strict=False)
    exact_source_quote: str | None = Field(
        max_length=1200,
        description="Verbatim excerpt copied from <untrusted_evidence>; required unless NOT_FOUND",
    )
    evidence_ref: EvidenceCitation | None
    numeric_mismatch: str | None = Field(
        description="Exact delta when figures disagree, e.g. 'thesis=94.2% vs paper=91.8%'",
    )
    graph_conflict_detected: bool = Field(
        description="True if Neo4j/LightRAG surfaced a newer paper contradicting this claim",
    )
    reasoning: str = Field(min_length=10, max_length=700)
    confidence: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_grounding(self) -> Self:
        if self.status != EntailmentStatus.NOT_FOUND and (
            not (self.exact_source_quote or "").strip() or self.evidence_ref is None
        ):
            raise ValueError(
                "exact_source_quote and evidence_ref are required unless status is NOT_FOUND"
            )
        return self

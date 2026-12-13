"""Audit progress payloads carried by RabbitMQ and SSE."""

from typing import Annotated, Literal

from pydantic import UUID7, Field

from citeguard_contracts._base import WireModel
from citeguard_contracts.audit import ClaimVerificationVerdict, ExtractedClaim
from citeguard_contracts.mcp import UnifiedDiff


class _RunEvent(WireModel):
    run_id: UUID7 = Field(strict=False)
    trace_url: str | None = None


class ClaimExtracted(_RunEvent):
    event: Literal["CLAIM_EXTRACTED"]
    claim_id: UUID7 = Field(strict=False)
    file_path: str
    claim: ExtractedClaim


class CacheHit(_RunEvent):
    event: Literal["CACHE_HIT"]
    claim_id: UUID7 = Field(strict=False)


class VerdictReady(_RunEvent):
    event: Literal["VERDICT_READY"]
    verdict: ClaimVerificationVerdict
    ungrounded: bool = False


class PatchReady(_RunEvent):
    event: Literal["PATCH_READY"]
    claim_id: UUID7 = Field(strict=False)
    patch_id: UUID7 = Field(strict=False)
    unified_diff: UnifiedDiff


class RunCompleted(_RunEvent):
    event: Literal["RUN_COMPLETED"]


class RunFailed(_RunEvent):
    event: Literal["RUN_FAILED"]
    reason: str = Field(min_length=1)


ProgressEvent = Annotated[
    ClaimExtracted | CacheHit | VerdictReady | PatchReady | RunCompleted | RunFailed,
    Field(discriminator="event"),
]

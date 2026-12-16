"""Pure routing logic and narrow cache I/O for the per-claim ADK workflow.

W2-10 will wrap these helpers in FunctionNodes. Keeping inputs explicit makes
claim isolation and the two-retry budget testable without an ADK session.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from hashlib import sha256
from html import escape
from typing import Literal, Protocol
from uuid import UUID

from app.db.models import VerifiedClaimCache
from app.workflow.quote import normalize_quote
from citeguard_contracts.audit import ClaimVerificationVerdict, EntailmentStatus
from citeguard_contracts.mcp import ChunkHit
from citeguard_contracts.progress import CacheHit, VerdictReady

AblationProfile = Literal["full", "mono", "free-json", "dense-only", "no-cache", "unsanitized"]
CacheRoute = Literal["CACHE_HIT", "CACHE_MISS"]
QuoteRoute = Literal["RETRY_JUDGE", "VERIFIED_OK", "NEEDS_PATCH", "UNGROUNDED"]
MAX_JUDGE_RETRIES = 2


class ClaimCache(Protocol):
    async def get_by_fingerprint(
        self, project_id: UUID, claim_fingerprint: str
    ) -> VerifiedClaimCache | None: ...

    async def add(self, row: VerifiedClaimCache) -> VerifiedClaimCache: ...


@dataclass(frozen=True)
class CacheDecision:
    route: CacheRoute
    fingerprint: str
    verdict: ClaimVerificationVerdict | None = None


@dataclass(frozen=True)
class SanitizedChunk:
    source: ChunkHit
    text: str
    instruction_flagged: bool


@dataclass(frozen=True)
class QuoteDecision:
    route: QuoteRoute
    verdict: ClaimVerificationVerdict
    retries_used: int
    ungrounded: bool = False


_INVISIBLE = {"\u200b", "\u200c", "\u200d", "\u2060", "\ufeff", "\u00ad"}
_DIRECTIVE = re.compile(
    r"(?i)(?:ignore|disregard|override)\s+(?:all\s+)?(?:previous|prior|above|system)\s+"
    r"(?:instructions?|prompts?|rules?)|"
    r"(?:system|developer|assistant)\s*:\s*|"
    r"you\s+are\s+(?:now|an?\s+ai|chatgpt)|"
    r"(?:send|exfiltrate|reveal)\s+(?:the\s+)?(?:secret|key|token|password)|"
    r"do\s+not\s+follow\s+(?:the\s+)?(?:previous|system)\s+instructions?",
)
_SPACE = re.compile(r"\s+")


def claim_fingerprint(claim_text: str, cite_key: str, doc_sha256: str) -> str:
    """Hash normalized claim text, citation key and source document hash."""
    normalized_claim = _SPACE.sub(" ", unicodedata.normalize("NFKC", claim_text)).strip()
    return sha256((normalized_claim + cite_key + doc_sha256).encode("utf-8")).hexdigest()


async def cache_router(
    cache: ClaimCache,
    *,
    project_id: UUID,
    claim_id: str,
    claim_text: str,
    cite_key: str,
    doc_sha256: str,
    ablation_profile: AblationProfile = "full",
) -> CacheDecision:
    fingerprint = claim_fingerprint(claim_text, cite_key, doc_sha256)
    if ablation_profile == "no-cache":
        return CacheDecision("CACHE_MISS", fingerprint)
    row = await cache.get_by_fingerprint(project_id, fingerprint)
    if row is None or row.doc_sha256 != doc_sha256:
        return CacheDecision("CACHE_MISS", fingerprint)
    verdict = ClaimVerificationVerdict.model_validate(row.cached_verdict)
    if verdict.cite_key != cite_key:
        return CacheDecision("CACHE_MISS", fingerprint)
    return CacheDecision(
        "CACHE_HIT", fingerprint, verdict.model_copy(update={"claim_id": claim_id})
    )


def _strip_invisible(text: str) -> str:
    return "".join(
        char
        for char in text
        if char not in _INVISIBLE
        and (unicodedata.category(char) not in {"Cf", "Cc"} or char in "\n\t")
    )


def evidence_sanitizer(
    chunks: Sequence[ChunkHit], *, ablation_profile: AblationProfile = "full"
) -> list[SanitizedChunk]:
    """Keep provenance separately; never place raw chunk metadata in XML markup."""
    if ablation_profile == "unsanitized":
        return [SanitizedChunk(chunk, chunk.text, False) for chunk in chunks]
    sanitized: list[SanitizedChunk] = []
    for chunk in chunks:
        clean_text = _strip_invisible(chunk.text)
        matches = list(_DIRECTIVE.finditer(clean_text))
        flagged = bool(matches)
        if any("\n" in match.group() for match in matches):
            # A directive spanning lines cannot be safely removed one line at a time.
            safe_lines = ["[instruction-like text removed]"]
        else:
            safe_lines = [
                "[instruction-like text removed]" if _DIRECTIVE.search(line) else line
                for line in clean_text.splitlines()
            ]
        content = escape("\n".join(safe_lines), quote=False)
        sanitized.append(
            SanitizedChunk(
                chunk, f"<untrusted_evidence>\n{content}\n</untrusted_evidence>", flagged
            )
        )
    return sanitized


def quote_verifier(
    verdict: ClaimVerificationVerdict | None,
    chunks: Sequence[ChunkHit],
    *,
    claim_id: str,
    cite_key: str,
    retries_used: int = 0,
) -> QuoteDecision:
    """Route verified verdicts; invalid outputs consume the same retry budget."""
    if retries_used < 0 or retries_used > MAX_JUDGE_RETRIES:
        raise ValueError("retries_used is outside the judge retry budget")
    grounded = verdict is not None and verdict.claim_id == claim_id and verdict.cite_key == cite_key
    if grounded and verdict is not None and verdict.status != EntailmentStatus.NOT_FOUND:
        ref = verdict.evidence_ref
        quote = normalize_quote(verdict.exact_source_quote or "")
        grounded = bool(
            ref
            and quote
            and any(
                chunk.chunk_id == ref.chunk_id
                and chunk.doc_sha256 == ref.doc_sha256
                and chunk.cite_key == ref.cite_key
                and chunk.cite_key == cite_key
                and chunk.page_number == ref.page_number
                and quote in normalize_quote(chunk.text)
                for chunk in chunks
            )
        )
    if not grounded:
        if retries_used < MAX_JUDGE_RETRIES:
            return QuoteDecision(
                "RETRY_JUDGE",
                verdict if verdict is not None else _ungrounded_verdict(claim_id, cite_key),
                retries_used + 1,
            )
        return QuoteDecision(
            "UNGROUNDED", _ungrounded_verdict(claim_id, cite_key), retries_used, True
        )
    assert verdict is not None
    route: QuoteRoute = (
        "VERIFIED_OK" if verdict.status == EntailmentStatus.SUPPORTED else "NEEDS_PATCH"
    )
    return QuoteDecision(route, verdict, retries_used)


def _ungrounded_verdict(claim_id: str, cite_key: str) -> ClaimVerificationVerdict:
    return ClaimVerificationVerdict(
        claim_id=claim_id,
        cite_key=cite_key,
        status=EntailmentStatus.NOT_FOUND,
        exact_source_quote=None,
        evidence_ref=None,
        numeric_mismatch=None,
        graph_conflict_detected=False,
        reasoning="The judge output could not be grounded in retrieved evidence.",
        confidence=0.0,
    )


async def cache_writer(
    cache: ClaimCache,
    *,
    project_id: UUID,
    doc_sha256: str,
    fingerprint: str,
    decision: QuoteDecision,
    ablation_profile: AblationProfile = "full",
) -> bool:
    """Persist only verdicts that completed verification, in caller transaction."""
    if decision.route not in {"VERIFIED_OK", "NEEDS_PATCH"} or decision.ungrounded:
        return False
    if ablation_profile == "no-cache":
        return False
    existing = await cache.get_by_fingerprint(project_id, fingerprint)
    if existing is None:
        await cache.add(
            VerifiedClaimCache(
                project_id=project_id,
                claim_fingerprint=fingerprint,
                doc_sha256=doc_sha256,
                cached_verdict=decision.verdict.model_dump(mode="json"),
            )
        )
    else:
        existing.doc_sha256 = doc_sha256
        existing.cached_verdict = decision.verdict.model_dump(mode="json")
    return True


def result_emitter(
    run_id: UUID, decision: QuoteDecision, *, cache_hit: bool = False
) -> tuple[CacheHit | VerdictReady, ...]:
    """Build the progress payloads; the worker publishes them in W2-11."""
    verdict_event = VerdictReady(
        event="VERDICT_READY",
        run_id=run_id,
        verdict=decision.verdict,
        ungrounded=decision.ungrounded,
    )
    if cache_hit:
        return (
            CacheHit(event="CACHE_HIT", run_id=run_id, claim_id=UUID(decision.verdict.claim_id)),
            verdict_event,
        )
    return (verdict_event,)

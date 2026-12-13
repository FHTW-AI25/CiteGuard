import json

import pytest
from pydantic import TypeAdapter, ValidationError

from citeguard_contracts.audit import (
    ClaimVerificationVerdict,
    EntailmentStatus,
    ExtractedClaimBatch,
)
from citeguard_contracts.mcp import BibEntry, IndexStatus, PageText
from citeguard_contracts.progress import ProgressEvent

ID = "0195a43c-5200-7c00-8000-000000000001"
EVIDENCE = {"doc_sha256": "a" * 64, "cite_key": "smith", "page_number": 1, "chunk_id": ID}
VERDICT = {
    "claim_id": ID,
    "cite_key": "smith",
    "exact_source_quote": None,
    "evidence_ref": None,
    "numeric_mismatch": None,
    "graph_conflict_detected": False,
    "reasoning": "The evidence was checked.",
    "confidence": 0.8,
}
CLAIM = {"claim_text": "The rate was 10%.", "cite_keys": ["smith"], "line_start": 3, "line_end": 3}
GROUNDED_STATUSES = [
    EntailmentStatus.SUPPORTED,
    EntailmentStatus.PARTIALLY_SUPPORTED,
    EntailmentStatus.CONTRADICTED,
]


@pytest.mark.parametrize("status", GROUNDED_STATUSES)
def test_grounded_verdict_round_trips(status: EntailmentStatus) -> None:
    data = {
        **VERDICT,
        "status": status.value,
        "exact_source_quote": "The rate was 10%.",
        "evidence_ref": EVIDENCE,
    }
    verdict = ClaimVerificationVerdict.model_validate(data)
    assert verdict.status is status
    assert ClaimVerificationVerdict.model_validate_json(verdict.model_dump_json()) == verdict


@pytest.mark.parametrize("status", GROUNDED_STATUSES)
@pytest.mark.parametrize(
    ("quote", "evidence"),
    [(None, None), (None, EVIDENCE), ("", EVIDENCE), ("  ", EVIDENCE), ("Some text", None)],
)
def test_grounding_requires_quote_and_evidence(
    status: EntailmentStatus, quote: str | None, evidence: dict[str, object] | None
) -> None:
    with pytest.raises(ValidationError, match="required unless status is NOT_FOUND"):
        ClaimVerificationVerdict.model_validate_json(
            json.dumps(
                {**VERDICT, "status": status, "exact_source_quote": quote, "evidence_ref": evidence}
            )
        )


def test_not_found_accepts_no_quote_or_evidence() -> None:
    verdict = ClaimVerificationVerdict.model_validate({**VERDICT, "status": "NOT_FOUND"})
    assert verdict.exact_source_quote is None
    assert verdict.evidence_ref is None


def test_verdict_json_schema_requires_nullable_fields() -> None:
    schema = ClaimVerificationVerdict.model_json_schema()
    assert set(schema["required"]) == set(schema["properties"])
    for field in ("exact_source_quote", "evidence_ref", "numeric_mismatch"):
        assert any(part.get("type") == "null" for part in schema["properties"][field]["anyOf"])
    for field in (
        "exact_source_quote",
        "evidence_ref",
        "numeric_mismatch",
        "graph_conflict_detected",
    ):
        data = {**VERDICT, "status": "NOT_FOUND"}
        del data[field]
        with pytest.raises(ValidationError, match="Field required"):
            ClaimVerificationVerdict.model_validate(data)


@pytest.mark.parametrize("bad_hash", ["Z" * 64, "A" * 64, "a" * 63, "a" * 65, "a" * 64 + "\n"])
def test_sha256_fields_reject_non_lowercase_hex(bad_hash: str) -> None:
    with pytest.raises(ValidationError):
        ClaimVerificationVerdict.model_validate(
            {
                **VERDICT,
                "status": "SUPPORTED",
                "exact_source_quote": "quote",
                "evidence_ref": {**EVIDENCE, "doc_sha256": bad_hash},
            }
        )
    with pytest.raises(ValidationError):
        BibEntry.model_validate(
            {"cite_key": "smith", "title": "Paper", "authors": [], "doc_sha256": bad_hash}
        )
    with pytest.raises(ValidationError):
        PageText.model_validate({"doc_sha256": bad_hash, "page_number": 1, "text": "quote"})


def test_verdict_rejects_coerced_and_unknown_fields() -> None:
    with pytest.raises(ValidationError) as error:
        ClaimVerificationVerdict.model_validate_json(
            json.dumps({**VERDICT, "status": "NOT_FOUND", "confidence": "0.8", "extra": True})
        )
    assert {item["type"] for item in error.value.errors()} == {"float_type", "extra_forbidden"}


def test_extracted_claim_batch_rejects_reversed_line_span() -> None:
    batch = {"file_path": "chapter.tex", "claims": [CLAIM]}
    assert ExtractedClaimBatch.model_validate(batch).claims[0].line_start == 3
    with pytest.raises(ValidationError, match="line_end must be at least line_start"):
        ExtractedClaimBatch.model_validate({**batch, "claims": [{**CLAIM, "line_end": 2}]})


@pytest.mark.parametrize(
    ("event", "payload"),
    [
        ("CLAIM_EXTRACTED", {"claim_id": ID, "file_path": "chapter.tex", "claim": CLAIM}),
        ("CACHE_HIT", {"claim_id": ID}),
        ("VERDICT_READY", {"verdict": {**VERDICT, "status": "NOT_FOUND"}}),
        ("PATCH_READY", {"claim_id": ID, "patch_id": ID, "unified_diff": "@@ -1 +1 @@"}),
        ("RUN_COMPLETED", {}),
        ("RUN_FAILED", {"reason": "Retry limit reached"}),
    ],
)
def test_progress_events_round_trip(event: str, payload: dict[str, object]) -> None:
    adapter: TypeAdapter[ProgressEvent] = TypeAdapter(ProgressEvent)
    data = {"event": event, "run_id": ID, **payload}
    message = adapter.validate_json(json.dumps(data))
    assert message.event == event
    assert adapter.dump_python(message, mode="json", exclude_unset=True) == data


def test_progress_event_rejects_invalid_discriminator_and_run_id() -> None:
    adapter: TypeAdapter[ProgressEvent] = TypeAdapter(ProgressEvent)
    with pytest.raises(ValidationError, match="union_tag_invalid"):
        adapter.validate_python({"event": "OTHER", "run_id": ID})
    with pytest.raises(ValidationError, match="UUID version 7"):
        adapter.validate_python({"event": "RUN_COMPLETED", "run_id": "a" * 32})


def test_index_status_has_a_closed_vocabulary() -> None:
    adapter: TypeAdapter[IndexStatus] = TypeAdapter(IndexStatus)
    assert adapter.validate_json('"INDEXED"') == "INDEXED"
    with pytest.raises(ValidationError, match="literal_error"):
        adapter.validate_json('"FAILED"')

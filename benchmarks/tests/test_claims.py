"""The rules in benchmarks/claims.py, and the committed data against them."""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from benchmarks.claims import (
    BenchmarkClaim,
    FailureMode,
    Label,
    check_set,
    load_claims,
)
from benchmarks.papers import cite_keys, load_papers

DATA = Path(__file__).resolve().parents[1] / "data"
CLAIMS_FILE = DATA / "claims.jsonl"

GROUND_TRUTH: dict[str, Any] = {
    "claim_id": "C001",
    "pair_id": "C001",
    "file": "chapter_clean.tex",
    "line": 12,
    "claim_text": "ConvNeXt-T reaches 82.1% top-1 accuracy on ImageNet-1k.",
    "cite_key": "liu2022convnext",
    "label": "SUPPORTED",
    "is_numeric": True,
    "gold_quote": "ConvNeXt-T 82.1",
    "gold_page": 5,
    "gold_evidence_kind": "table",
    "annotator": "D",
    "verifier": "B",
}


def claim(**overrides: Any) -> BenchmarkClaim:
    return BenchmarkClaim.model_validate(GROUND_TRUTH | overrides)


def test_a_ground_truth_claim_validates() -> None:
    assert claim().is_corruption is False


def test_a_corruption_needs_a_failure_mode() -> None:
    with pytest.raises(ValidationError, match="needs a failure_mode"):
        claim(claim_id="C001b", file="chapter_corrupted.tex", label="CONTRADICTED")


def test_a_ground_truth_claim_is_supported() -> None:
    with pytest.raises(ValidationError, match="a ground-truth claim is SUPPORTED"):
        claim(label="CONTRADICTED")


def test_a_corruption_lives_in_the_corrupted_file() -> None:
    with pytest.raises(ValidationError, match="must live in chapter_corrupted.tex"):
        claim(claim_id="C001b", label="NOT_FOUND", failure_mode="fabricated_metric")


def test_the_claim_id_must_match_its_pair() -> None:
    with pytest.raises(ValidationError, match="does not belong to pair"):
        claim(claim_id="C002")


@pytest.mark.parametrize("field", ["gold_quote", "gold_page", "gold_evidence_kind"])
def test_a_grounded_label_names_its_evidence(field: str) -> None:
    with pytest.raises(ValidationError, match=f"needs.*{field}"):
        claim(**{field: None})


def test_not_found_needs_no_quote() -> None:
    verdict = claim(
        claim_id="C001b",
        file="chapter_corrupted.tex",
        label="NOT_FOUND",
        failure_mode="fabricated_metric",
        gold_quote=None,
        gold_page=None,
        gold_evidence_kind=None,
    )
    assert verdict.label is Label.NOT_FOUND


def test_numeric_drift_records_both_values() -> None:
    with pytest.raises(ValidationError, match="record both values"):
        claim(
            claim_id="C001b",
            file="chapter_corrupted.tex",
            label="CONTRADICTED",
            failure_mode="numeric_drift",
        )


def test_a_citation_key_swap_records_the_right_paper() -> None:
    with pytest.raises(ValidationError, match="record gold_cite_key"):
        claim(
            claim_id="C001b",
            file="chapter_corrupted.tex",
            label="NOT_FOUND",
            failure_mode="citation_key_swap",
            gold_quote=None,
            gold_page=None,
            gold_evidence_kind=None,
        )


def test_a_contradiction_probe_records_the_conflicting_paper() -> None:
    with pytest.raises(ValidationError, match="conflicting paper and passage"):
        claim(graph_conflict_expected=True)


def test_a_corruption_is_never_a_contradiction_probe() -> None:
    with pytest.raises(ValidationError, match="SUPPORTED ground-truth claim"):
        claim(
            claim_id="C001b",
            file="chapter_corrupted.tex",
            label="CONTRADICTED",
            failure_mode="polarity_inversion",
            graph_conflict_expected=True,
        )


def test_an_annotator_does_not_verify_their_own_claim() -> None:
    with pytest.raises(ValidationError, match="verified by its own annotator"):
        claim(verifier="D")


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        claim(notes="a field nobody agreed on")


def test_check_set_finds_duplicates_and_unknown_papers() -> None:
    first = claim()
    second = claim(cite_key="nobody2099nothing")
    problems = check_set([first, second], cite_keys())
    assert any("is used 2 times" in p for p in problems)
    assert any("not in papers.csv" in p for p in problems)


def test_check_set_rejects_a_lopsided_pair() -> None:
    both_clean = [claim(), claim(claim_id="C001", line=13)]
    assert any(
        "one ground-truth claim and one corruption" in p for p in check_set(both_clean, cite_keys())
    )


# --- the committed data -------------------------------------------------------


def test_the_corpus_meets_the_protocol() -> None:
    papers = load_papers()
    assert 15 <= len(papers) <= 20, "EVALUATION.md asks for 15 to 20 papers"
    assert len({p.cite_key for p in papers}) == len(papers), "cite keys must be unique"
    assert len({p.arxiv_id for p in papers}) == len(papers), "a paper appears once"
    for paper in papers:
        assert paper.year >= 2022, f"{paper.cite_key} predates the agreed 2022 cut-off"
        assert "v" in paper.arxiv_id, f"{paper.cite_key} is not pinned to an arXiv version"
        assert len(paper.sha256) == 64, f"{paper.cite_key} has no usable hash"
        assert "ND" not in paper.licence and "NC" not in paper.licence, (
            f"{paper.cite_key} is licensed {paper.licence}, which we agreed to avoid"
        )


def test_the_committed_claims_are_valid() -> None:
    claims = load_claims(CLAIMS_FILE)
    assert claims, "claims.jsonl is empty"
    assert check_set(claims, cite_keys()) == []


def test_every_committed_record_round_trips() -> None:
    """A record written by hand must survive a parse and dump unchanged."""
    for raw in CLAIMS_FILE.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        original = json.loads(raw)
        parsed = BenchmarkClaim.model_validate(original).model_dump(exclude_none=True)
        assert {k: v for k, v in parsed.items() if v is not False} | original == original | {
            k: v for k, v in parsed.items() if v is not False
        }


def test_corruption_labels_follow_the_defaults() -> None:
    """Any deviation from EVALUATION.md's expected label needs a deliberate note."""
    from benchmarks.claims import EXPECTED_LABEL

    for record in load_claims(CLAIMS_FILE):
        if record.failure_mode is not None:
            expected = EXPECTED_LABEL[FailureMode(record.failure_mode)]
            assert record.label is expected, (
                f"{record.claim_id} is {record.label}, the default for "
                f"{record.failure_mode} is {expected}"
            )


def test_each_label_points_at_its_own_line_in_the_chapter() -> None:
    """The join key. If a line is inserted or reflowed, every later label silently moves."""
    for record in load_claims(CLAIMS_FILE):
        source = DATA / record.file
        lines = source.read_text(encoding="utf-8").splitlines()
        assert record.line <= len(lines), (
            f"{record.claim_id} points at line {record.line}, {record.file} has {len(lines)}"
        )
        assert lines[record.line - 1] == record.claim_text, (
            f"{record.claim_id}: {record.file}:{record.line} does not hold its claim_text"
        )


def test_every_cited_paper_is_in_the_corpus_and_carries_enough_claims() -> None:
    claims = [c for c in load_claims(CLAIMS_FILE) if not c.is_corruption]
    per_paper: dict[str, int] = {}
    for record in claims:
        per_paper[record.cite_key] = per_paper.get(record.cite_key, 0) + 1
    assert set(per_paper) <= cite_keys()
    for key, count in sorted(per_paper.items()):
        assert 4 <= count <= 6, f"{key} has {count} claims; EVALUATION.md asks for 4 to 6"


def test_the_bibliography_matches_the_corpus() -> None:
    """references.bib is generated from papers.csv, so the two cannot disagree."""
    bib = (DATA / "references.bib").read_text(encoding="utf-8")
    entries = dict(re.findall(r"@misc\{([^,]+),.*?eprint\s*=\s*\{([^}]+)\}", bib, re.S))
    papers = {p.cite_key: p.arxiv_id for p in load_papers()}
    assert entries == papers


def test_every_claim_cites_before_the_full_stop() -> None:
    """The development chapter writes `… text \\cite{key}.`; the benchmark must match,
    or extraction is developed against one style and measured on another."""
    for record in load_claims(CLAIMS_FILE):
        assert record.claim_text.endswith("}."), (
            f"{record.claim_id} does not end with the citation before the full stop"
        )


def test_the_chapters_match_claims_jsonl() -> None:
    """`build_claims --check` must be clean, or a .tex was edited by hand."""
    from benchmarks.build_claims import main as build

    assert build(["--check", "--file", str(CLAIMS_FILE)]) == 0


def test_the_bibliography_is_what_the_generator_produces() -> None:
    from benchmarks.papers import load_papers as papers_of
    from benchmarks.papers import render_bibliography

    expected = render_bibliography(papers_of())
    assert (DATA / "references.bib").read_text(encoding="utf-8") == expected


def test_every_paper_records_its_authors() -> None:
    for paper in load_papers():
        assert paper.authors.strip(), f"{paper.cite_key} has no authors"

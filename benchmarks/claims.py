"""The `claims.jsonl` record and the rules it has to satisfy.

This is the binding shape of the benchmark labels described in
[EVALUATION.md](../docs/EVALUATION.md) "Format". One JSON object per line, and
`(file, line)` is the key the evaluator joins on against the system's
`claim_audits.line_start`.

One field goes beyond the document: `gold_evidence_kind`. EVALUATION.md requires
"at least 15 claims whose evidence is in a table", and nothing in the recorded
fields says whether a quote came from a table, so the rule could not be checked.
Adding the field is proposed together with this file.
"""

import json
import re
from collections import Counter
from collections.abc import Iterable, Iterator
from enum import StrEnum
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

CLEAN_FILE = "chapter_clean.tex"
CORRUPTED_FILE = "chapter_corrupted.tex"

# C017 is a ground-truth claim, C017b its corrupted twin.
CLAIM_ID = re.compile(r"^C\d{3}b?$")
PAIR_ID = re.compile(r"^C\d{3}$")
# The \cite in the sentence itself, which must name the same paper as cite_key.
CITE_COMMAND = re.compile(r"\\cite\{([^}]*)\}")


class Label(StrEnum):
    SUPPORTED = "SUPPORTED"
    PARTIALLY_SUPPORTED = "PARTIALLY_SUPPORTED"
    CONTRADICTED = "CONTRADICTED"
    NOT_FOUND = "NOT_FOUND"


class FailureMode(StrEnum):
    NUMERIC_DRIFT = "numeric_drift"
    POLARITY_INVERSION = "polarity_inversion"
    SCOPE_INFLATION = "scope_inflation"
    CITATION_KEY_SWAP = "citation_key_swap"
    FABRICATED_METRIC = "fabricated_metric"


# The label each corruption is expected to carry. EVALUATION.md calls these
# defaults: the reviewer may change one against the paper, with a note.
EXPECTED_LABEL = {
    FailureMode.NUMERIC_DRIFT: Label.CONTRADICTED,
    FailureMode.POLARITY_INVERSION: Label.CONTRADICTED,
    FailureMode.SCOPE_INFLATION: Label.PARTIALLY_SUPPORTED,
    FailureMode.CITATION_KEY_SWAP: Label.NOT_FOUND,
    FailureMode.FABRICATED_METRIC: Label.NOT_FOUND,
}

# The frozen suite, from EVALUATION.md "Corruptions" and "Ground-truth claims".
TARGET_PAIRS = 90
TARGET_CORRUPTIONS = {
    FailureMode.NUMERIC_DRIFT: 25,
    FailureMode.POLARITY_INVERSION: 10,
    FailureMode.SCOPE_INFLATION: 15,
    FailureMode.CITATION_KEY_SWAP: 20,
    FailureMode.FABRICATED_METRIC: 20,
}
MIN_NUMERIC_CLAIMS = 45
MIN_TABLE_EVIDENCE = 15
MIN_GRAPH_CONFLICTS = 10
CLAIMS_PER_PAPER = (4, 6)


class BenchmarkClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_id: str = Field(pattern=CLAIM_ID.pattern)
    pair_id: str = Field(pattern=PAIR_ID.pattern)
    file: Literal["chapter_clean.tex", "chapter_corrupted.tex"]
    line: int = Field(ge=1)
    claim_text: str = Field(min_length=1)
    cite_key: str = Field(min_length=1)
    label: Label
    failure_mode: FailureMode | None = None
    is_numeric: bool

    gold_quote: str | None = None
    gold_page: int | None = Field(default=None, ge=1)
    gold_evidence_kind: Literal["text", "table"] | None = None
    gold_value_paper: str | None = None
    gold_value_claim: str | None = None
    # The paper that does support a claim whose cite key was swapped.
    gold_cite_key: str | None = None

    graph_conflict_expected: bool = False
    conflicting_cite_key: str | None = None
    conflicting_quote: str | None = None

    annotator: str = Field(min_length=1)
    # Set once a second member has checked the claim against the paper. A claim
    # is written first and verified later, so None is a real state, not an omission.
    verifier: str | None = Field(default=None, min_length=1)

    @property
    def is_corruption(self) -> bool:
        return self.claim_id.endswith("b")

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.claim_id.removesuffix("b") != self.pair_id:
            raise ValueError(f"claim_id {self.claim_id} does not belong to pair {self.pair_id}")

        expected_file = CORRUPTED_FILE if self.is_corruption else CLEAN_FILE
        if self.file != expected_file:
            raise ValueError(f"{self.claim_id} must live in {expected_file}, not {self.file}")

        if self.is_corruption:
            if self.failure_mode is None:
                raise ValueError(f"{self.claim_id} is a corruption and needs a failure_mode")
        else:
            if self.failure_mode is not None:
                raise ValueError(f"{self.claim_id} is a ground-truth claim and has no failure_mode")
            if self.label is not Label.SUPPORTED:
                raise ValueError(f"a ground-truth claim is SUPPORTED, {self.claim_id} is not")

        # The grounding rule: a label other than NOT_FOUND names its evidence.
        if self.label is not Label.NOT_FOUND:
            missing = [
                name
                for name, value in (
                    ("gold_quote", self.gold_quote),
                    ("gold_page", self.gold_page),
                    ("gold_evidence_kind", self.gold_evidence_kind),
                )
                if value is None or (isinstance(value, str) and not value.strip())
            ]
            if missing:
                raise ValueError(f"{self.claim_id} is {self.label} and needs {', '.join(missing)}")

        if self.failure_mode is FailureMode.NUMERIC_DRIFT and not (
            self.gold_value_paper and self.gold_value_claim
        ):
            raise ValueError(f"{self.claim_id} drifts a number; record both values")
        if self.failure_mode is FailureMode.CITATION_KEY_SWAP and not self.gold_cite_key:
            raise ValueError(f"{self.claim_id} swaps the cite key; record gold_cite_key")

        if self.graph_conflict_expected:
            if self.is_corruption or self.label is not Label.SUPPORTED:
                raise ValueError(
                    f"{self.claim_id}: a contradiction probe is a SUPPORTED ground-truth claim"
                )
            if not (self.conflicting_cite_key and self.conflicting_quote):
                raise ValueError(f"{self.claim_id}: record the conflicting paper and passage")

        if self.verifier is not None and self.annotator == self.verifier:
            raise ValueError(f"{self.claim_id} was verified by its own annotator")
        return self


def load_claims(path: Path) -> list[BenchmarkClaim]:
    """Parse a `claims.jsonl`. Raises on the first malformed or invalid record."""
    claims = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            claims.append(BenchmarkClaim.model_validate(json.loads(raw)))
        except Exception as exc:
            raise ValueError(f"{path.name} line {number}: {exc}") from exc
    return claims


def check_set(claims: Iterable[BenchmarkClaim], known_cite_keys: set[str]) -> list[str]:
    """Problems that only show up across records. Empty means the set is sound."""
    claims = list(claims)
    problems: list[str] = []

    for field, counts in (
        ("claim_id", Counter(c.claim_id for c in claims)),
        ("(file, line)", Counter((c.file, c.line) for c in claims)),
    ):
        for value, count in counts.items():
            if count > 1:
                problems.append(f"{field} {value} is used {count} times")

    for claim in claims:
        for name, key in (
            ("cite_key", claim.cite_key),
            ("gold_cite_key", claim.gold_cite_key),
            ("conflicting_cite_key", claim.conflicting_cite_key),
        ):
            if key and key not in known_cite_keys:
                problems.append(f"{claim.claim_id}: {name} {key!r} is not in papers.csv")
        if claim.conflicting_cite_key and claim.conflicting_cite_key == claim.cite_key:
            problems.append(f"{claim.claim_id}: the conflicting paper is the cited paper")

        # The label and the sentence must name the same paper: the extractor reads
        # the cite key out of the text, and a disagreement scores the wrong paper.
        in_text = CITE_COMMAND.findall(claim.claim_text)
        if len(in_text) != 1:
            problems.append(
                f"{claim.claim_id}: claim_text has {len(in_text)} \\cite commands, not 1"
            )
        elif in_text[0].strip() != claim.cite_key:
            problems.append(
                f"{claim.claim_id}: cite_key is {claim.cite_key!r} "
                f"but the sentence cites {in_text[0].strip()!r}"
            )

        if claim.failure_mode is FailureMode.CITATION_KEY_SWAP and (
            claim.gold_cite_key == claim.cite_key
        ):
            problems.append(f"{claim.claim_id}: the swapped key is the one that supports the claim")
        if claim.failure_mode is FailureMode.NUMERIC_DRIFT:
            if claim.gold_value_paper == claim.gold_value_claim:
                problems.append(f"{claim.claim_id}: the drifted number equals the paper's")
            if not claim.is_numeric:
                problems.append(f"{claim.claim_id}: a numeric drift needs is_numeric")

    by_pair: dict[str, list[BenchmarkClaim]] = {}
    for claim in claims:
        by_pair.setdefault(claim.pair_id, []).append(claim)
    for pair_id, members in sorted(by_pair.items()):
        if len(members) > 2:
            problems.append(f"pair {pair_id} has {len(members)} claims")
        elif len(members) == 2 and sum(c.is_corruption for c in members) != 1:
            problems.append(f"pair {pair_id} needs one ground-truth claim and one corruption")

    return problems


def describe_progress(claims: Iterable[BenchmarkClaim]) -> Iterator[str]:
    """How far the set is from the frozen suite. Reported, never enforced."""
    claims = list(claims)
    base = [c for c in claims if not c.is_corruption]
    corrupted = [c for c in claims if c.is_corruption]

    yield f"ground-truth claims   {len(base):>3} / {TARGET_PAIRS}"
    yield f"corruptions           {len(corrupted):>3} / {TARGET_PAIRS}"
    yield f"numeric claims        {sum(c.is_numeric for c in base):>3} / {MIN_NUMERIC_CLAIMS} min"
    table = sum(c.gold_evidence_kind == "table" for c in base)
    yield f"table evidence        {table:>3} / {MIN_TABLE_EVIDENCE} min"
    probes = sum(c.graph_conflict_expected for c in base)
    yield f"contradiction probes  {probes:>3} / {MIN_GRAPH_CONFLICTS} min"
    yield f"awaiting a verifier   {sum(c.verifier is None for c in claims):>3}"

    modes = Counter(c.failure_mode for c in corrupted if c.failure_mode)
    for mode, target in TARGET_CORRUPTIONS.items():
        yield f"  {mode.value:<20}{modes.get(mode, 0):>3} / {target}"

    per_paper = Counter(c.cite_key for c in base)
    low, high = CLAIMS_PER_PAPER
    over = sorted(key for key, n in per_paper.items() if n > high)
    yield f"papers covered        {len(per_paper):>3}"
    if over:
        yield f"  over {high} claims: {', '.join(over)}"

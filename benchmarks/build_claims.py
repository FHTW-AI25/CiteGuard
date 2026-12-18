"""Rewrite the claim chapters from `claims.jsonl` and renumber the labels.

    uv run python -m benchmarks.build_claims
    uv run python -m benchmarks.build_claims --check    # fail if anything would change

`claims.jsonl` is the source of truth. This writes one line per claim into
`chapter_clean.tex` and `chapter_corrupted.tex` in record order and sets each
record's `line` to where its sentence actually landed, so the two can never
drift apart. Add a claim by appending a record and running this; never edit a
`.tex` by hand.

Renumbering changes the join key, so do it before the set is frozen, not after.
"""

import argparse
import json
import sys
from pathlib import Path

from benchmarks.claims import CLEAN_FILE, CORRUPTED_FILE, load_claims

DATA = Path(__file__).resolve().parent / "data"

HEADERS = {
    CLEAN_FILE: """% Benchmark ground-truth claims, clean (EVALUATION.md "Ground-truth claims").
% Generated from claims.jsonl by `python -m benchmarks.build_claims`; do not edit.
% One claim per line: the line number is the key claims.jsonl joins on.

\\chapter{Efficient Image Classification Architectures}
\\label{ch:bench}
""",
    CORRUPTED_FILE: """% Benchmark corrupted twins (EVALUATION.md "Corruptions").
% Generated from claims.jsonl by `python -m benchmarks.build_claims`; do not edit.

\\chapter{Efficient Image Classification Architectures}
\\label{ch:bench-corrupted}
""",
}


def render(claims: list[dict[str, object]], name: str) -> tuple[str, dict[str, int]]:
    """Return the chapter text and the line each claim ended up on."""
    lines = HEADERS[name].rstrip("\n").split("\n")
    placed: dict[str, int] = {}
    for record in claims:
        if record["file"] != name:
            continue
        lines.append("")
        lines.append(str(record["claim_text"]))
        placed[str(record["claim_id"])] = len(lines)
    return "\n".join(lines) + "\n", placed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="report changes, write nothing")
    parser.add_argument("--file", type=Path, default=DATA / "claims.jsonl")
    args = parser.parse_args(argv)

    load_claims(args.file)  # reject an invalid record before touching anything
    records: list[dict[str, object]] = [
        json.loads(line)
        for line in args.file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    stale = 0
    for name in (CLEAN_FILE, CORRUPTED_FILE):
        text, placed = render(records, name)
        if not placed:
            continue
        target = DATA / name
        if not target.exists() or target.read_text(encoding="utf-8") != text:
            stale += 1
            print(f"{'would rewrite' if args.check else 'rewrote'} {name}")
            if not args.check:
                target.write_text(text, encoding="utf-8", newline="\n")
        for record in records:
            claim_id = str(record["claim_id"])
            if claim_id in placed and record["line"] != placed[claim_id]:
                stale += 1
                print(f"{claim_id}: line {record['line']} -> {placed[claim_id]}")
                record["line"] = placed[claim_id]

    if stale and not args.check:
        with args.file.open("w", encoding="utf-8", newline="\n") as handle:
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    if not stale:
        print("chapters and line numbers are up to date")
        return 0
    return 1 if args.check else 0


if __name__ == "__main__":
    sys.exit(main())

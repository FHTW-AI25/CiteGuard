"""Check a `claims.jsonl` against EVALUATION.md before it is committed.

    uv run python -m benchmarks.validate_claims
    uv run python -m benchmarks.validate_claims --file some/other/claims.jsonl

Exits non-zero when a record is invalid or two records disagree, so it can run
in CI. Distance from the frozen 180-claim suite is printed but never fails:
the set is built over two weeks and is incomplete until W2-14.
"""

import argparse
import sys
from pathlib import Path

from benchmarks.claims import check_set, describe_progress, load_claims
from benchmarks.papers import cite_keys

DEFAULT_CLAIMS = Path(__file__).resolve().parent / "data" / "claims.jsonl"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=DEFAULT_CLAIMS)
    args = parser.parse_args(argv)

    if not args.file.exists():
        print(f"no claims file at {args.file}")
        return 1

    try:
        claims = load_claims(args.file)
    except ValueError as exc:
        print(f"invalid record: {exc}")
        return 1

    problems = check_set(claims, cite_keys())
    for problem in problems:
        print(f"problem: {problem}")

    print(f"\n{len(claims)} records read from {args.file.name}")
    for line in describe_progress(claims):
        print(f"  {line}")

    if problems:
        print(f"\n{len(problems)} problem(s)")
        return 1
    print("\nno problems")
    return 0


if __name__ == "__main__":
    sys.exit(main())

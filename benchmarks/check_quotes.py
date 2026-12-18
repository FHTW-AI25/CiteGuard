"""Check every gold quote against the paper it cites.

    uv run python -m benchmarks.papers        # the PDFs have to be there first
    uv run python -m benchmarks.check_quotes

A label is only worth as much as its quote, and a quote that `quote_verifier`
cannot find will fail a correct answer at evaluation time. So this uses the same
`normalize_quote` as the verifier (AGENTS.md: one shared normalisation), not a
looser whitespace collapse: a quote that passes here is one the running system
can also find.

Two PDF parsers split lines differently, so a quote that spans a hyphenated line
break is fragile whatever this script says. Prefer a quote that fits on one line.

Exits non-zero on a mismatch. Without the PDFs it reports that and exits 0, so
it can run anywhere; CI does not download 19 papers.
"""

import argparse
import sys
from pathlib import Path

from app.workflow.quote import normalize_quote
from benchmarks.claims import load_claims
from benchmarks.papers import PDF_DIR, load_papers
from benchmarks.validate_claims import DEFAULT_CLAIMS


def page_texts(pdf: Path) -> list[str]:
    from pypdf import PdfReader

    return [normalize_quote(page.extract_text() or "") for page in PdfReader(pdf).pages]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=DEFAULT_CLAIMS)
    parser.add_argument("--directory", type=Path, default=PDF_DIR)
    args = parser.parse_args(argv)

    by_key = {paper.cite_key: paper for paper in load_papers()}
    claims = [c for c in load_claims(args.file) if c.gold_quote]

    missing_pdfs = {
        c.cite_key for c in claims if not (args.directory / by_key[c.cite_key].filename).exists()
    }
    if missing_pdfs:
        print(f"no PDFs in {args.directory} for {len(missing_pdfs)} paper(s)")
        print("run: uv run python -m benchmarks.papers")
        return 0

    cache: dict[str, list[str]] = {}
    problems = 0
    for claim in claims:
        paper = by_key[claim.cite_key]
        if paper.cite_key not in cache:
            cache[paper.cite_key] = page_texts(args.directory / paper.filename)
        pages = cache[paper.cite_key]
        quote = normalize_quote(claim.gold_quote or "")

        elsewhere = [n for n, text in enumerate(pages, start=1) if quote in text]
        if (
            claim.gold_page
            and claim.gold_page <= len(pages)
            and quote in pages[claim.gold_page - 1]
        ):
            extra = [n for n in elsewhere if n != claim.gold_page]
            note = f"  (also on {extra})" if extra else ""
            print(f"ok       {claim.claim_id}  {paper.cite_key} p{claim.gold_page}{note}")
        elif elsewhere:
            print(f"WRONG    {claim.claim_id}  says p{claim.gold_page}, found on {elsewhere}")
            problems += 1
        else:
            print(f"MISSING  {claim.claim_id}  {paper.cite_key}: {quote[:70]!r}")
            problems += 1

    print(f"\n{len(claims) - problems}/{len(claims)} quotes verified")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

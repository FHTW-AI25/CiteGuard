"""The benchmark corpus list and the script that fetches its PDFs.

    uv run python -m benchmarks.papers            # download into benchmarks/data/pdfs
    uv run python -m benchmarks.papers --check    # only verify what is already there

PDFs are not committed. `papers.csv` pins each paper to an arXiv version and the
SHA-256 of that version's PDF, so a download that does not match is refused
rather than quietly changing the corpus under the labels.
"""

import argparse
import csv
import hashlib
import sys
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
PAPERS_CSV = DATA / "papers.csv"
PDF_DIR = DATA / "pdfs"
# arXiv asks automated clients to leave a gap between requests.
REQUEST_DELAY_SECONDS = 3.0


@dataclass(frozen=True)
class Paper:
    cite_key: str
    arxiv_id: str
    title: str
    year: int
    licence: str
    sha256: str

    @property
    def url(self) -> str:
        return f"https://arxiv.org/pdf/{self.arxiv_id}"

    @property
    def filename(self) -> str:
        return f"{self.arxiv_id}.pdf"


def load_papers(path: Path = PAPERS_CSV) -> list[Paper]:
    with path.open(encoding="utf-8", newline="") as handle:
        return [
            Paper(
                cite_key=row["cite_key"],
                arxiv_id=row["arxiv_id"],
                title=row["title"],
                year=int(row["year"]),
                licence=row["licence"],
                sha256=row["sha256"],
            )
            for row in csv.DictReader(handle)
        ]


def cite_keys(path: Path = PAPERS_CSV) -> set[str]:
    return {paper.cite_key for paper in load_papers(path)}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch(paper: Paper, directory: Path) -> str:
    """Download one PDF, keeping it only if it hashes to the pinned value.

    The file is written after the check, not before: a body that is not the
    pinned PDF (arXiv serves an HTML holding page often enough) would otherwise
    stay on disk, and every later run would find it, skip the download and
    report the same mismatch forever.
    """
    with urllib.request.urlopen(paper.url, timeout=120) as response:  # noqa: S310
        body: bytes = response.read()
    actual = digest(body)
    if actual == paper.sha256:
        directory.mkdir(parents=True, exist_ok=True)
        (directory / paper.filename).write_bytes(body)
    return actual


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify local files, download nothing")
    parser.add_argument("--directory", type=Path, default=PDF_DIR)
    args = parser.parse_args(argv)

    papers = load_papers()
    failures = 0
    for index, paper in enumerate(papers):
        target = args.directory / paper.filename
        if target.exists():
            actual = digest(target.read_bytes())
        elif args.check:
            print(f"MISSING  {paper.cite_key:<24} {paper.filename}")
            failures += 1
            continue
        else:
            if index:
                time.sleep(REQUEST_DELAY_SECONDS)
            actual = fetch(paper, args.directory)

        if actual == paper.sha256:
            print(f"ok       {paper.cite_key:<24} {paper.arxiv_id}")
        else:
            print(
                f"MISMATCH {paper.cite_key:<24} expected {paper.sha256}\n{'':33}got      {actual}"
            )
            failures += 1

    print(f"\n{len(papers) - failures}/{len(papers)} papers verified")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

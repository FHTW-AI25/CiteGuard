import hashlib
import re
from pathlib import Path

import bibtexparser  # type: ignore[import-untyped]
from bibtexparser.bparser import BibTexParser  # type: ignore[import-untyped]

from citeguard_contracts.mcp import BibEntry
from latex_mcp.paths import resolve_project_file


def normalize_text(value: str) -> str:
    """Remove protective braces and normalize whitespace."""
    return " ".join(value.replace("{", "").replace("}", "").split())


def resolve_bibtex_key(
    project_id: str,
    bib_path: str,
    cite_key: str,
) -> BibEntry:
    """Resolve citation metadata from a project bibliography."""
    path = resolve_project_file(project_id, bib_path)

    parser = BibTexParser(ignore_nonstandard_types=False)
    database = bibtexparser.loads(
        path.read_text(encoding="utf-8"),
        parser=parser,
    )

    entry = database.entries_dict.get(cite_key)

    if entry is None:
        raise ValueError(f"Citation key not found: {cite_key}")

    authors = [
        normalize_text(author)
        for author in re.split(
            r"\s+and\s+",
            entry.get("author", ""),
            flags=re.IGNORECASE,
        )
        if author.strip()
    ]

    year = entry.get("year", "").strip()
    doi = entry.get("doi", "").strip()

    doi = re.sub(
        r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)",
        "",
        doi,
        flags=re.IGNORECASE,
    )

    arxiv_id = entry.get("arxivid") or entry.get("arxiv_id")

    if not arxiv_id and entry.get("archiveprefix", "").lower() == "arxiv":
        arxiv_id = entry.get("eprint")

    doc_sha256: str | None = None
    local_file = entry.get("file", "").strip()

    if local_file and Path(local_file).suffix.lower() == ".pdf":
        try:
            pdf_path = resolve_project_file(project_id, local_file)
        except FileNotFoundError:
            pass
        else:
            with pdf_path.open("rb") as pdf:
                doc_sha256 = hashlib.file_digest(pdf, "sha256").hexdigest()

    return BibEntry(
        cite_key=cite_key,
        title=normalize_text(entry.get("title", "")),
        authors=authors,
        year=int(year) if re.fullmatch(r"[0-9]{4}", year) else None,
        doi=doi or None,
        arxiv_id=arxiv_id or None,
        doc_sha256=doc_sha256,
    )

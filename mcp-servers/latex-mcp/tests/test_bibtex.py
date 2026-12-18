import hashlib
from pathlib import Path

import pytest

from latex_mcp.bibtex import resolve_bibtex_key
from latex_mcp.paths import resolve_project_file


@pytest.fixture
def bibliography(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Path:
    project = tmp_path / "project-1"
    project.mkdir()

    bib = project / "references.bib"
    bib.write_text(
        """
@article{smith2024,
    title = {Energy Efficiency in {Buildings}},
    author = {John Smith and Alice Brown},
    year = {2024},
    doi = {https://doi.org/10.1234/example},
    file = {paper.pdf}
}

@misc{jones2023,
    title = {Building Control},
    author = {Jane Jones},
    year = {2023},
    archiveprefix = {arXiv},
    eprint = {2301.12345}
}

@misc{minimal,
    title = {Minimal Entry}
}

@article{unsafe,
    title = {Unsafe Path},
    file = {../secret.pdf}
}
""",
        encoding="utf-8",
    )

    (project / "paper.pdf").write_bytes(b"Sample PDF content")

    def resolve(project_id: str, file_path: str) -> Path:
        return resolve_project_file(
            project_id,
            file_path,
            projects_root=tmp_path,
        )

    monkeypatch.setattr(
        "latex_mcp.bibtex.resolve_project_file",
        resolve,
    )

    return project


def test_resolve_complete_entry(bibliography: Path) -> None:
    result = resolve_bibtex_key("project-1", "references.bib", "smith2024")

    assert result.cite_key == "smith2024"
    assert result.title == "Energy Efficiency in Buildings"
    assert result.authors == ["John Smith", "Alice Brown"]
    assert result.year == 2024
    assert result.doi == "10.1234/example"


def test_resolve_arxiv(bibliography: Path) -> None:
    result = resolve_bibtex_key("project-1", "references.bib", "jones2023")

    assert result.arxiv_id == "2301.12345"
    assert result.doi is None


def test_resolve_pdf_checksum(bibliography: Path) -> None:
    result = resolve_bibtex_key("project-1", "references.bib", "smith2024")

    expected = hashlib.sha256((bibliography / "paper.pdf").read_bytes()).hexdigest()

    assert result.doc_sha256 == expected


def test_missing_optional_fields(bibliography: Path) -> None:
    result = resolve_bibtex_key("project-1", "references.bib", "minimal")

    assert result.authors == []
    assert result.year is None
    assert result.doi is None
    assert result.arxiv_id is None
    assert result.doc_sha256 is None


def test_missing_citation_key(bibliography: Path) -> None:
    with pytest.raises(ValueError, match="Citation key not found"):
        resolve_bibtex_key("project-1", "references.bib", "unknown")


def test_reject_unsafe_pdf_path(bibliography: Path) -> None:
    with pytest.raises(ValueError):
        resolve_bibtex_key("project-1", "references.bib", "unsafe")


def test_reject_unsafe_bib_path(bibliography: Path) -> None:
    with pytest.raises(ValueError):
        resolve_bibtex_key("project-1", "../references.bib", "smith2024")

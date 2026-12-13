from pathlib import Path

import pytest

from latex_mcp.paths import resolve_project_file


@pytest.fixture
def projects_root(tmp_path: Path) -> Path:
    project = tmp_path / "project-1"
    project.mkdir()
    (project / "chapter.tex").write_text("Sample text")

    other_project = tmp_path / "project-2"
    other_project.mkdir()
    (other_project / "secret.tex").write_text("Private text")

    return tmp_path


def test_valid_path(projects_root: Path) -> None:
    result = resolve_project_file("project-1", "chapter.tex", projects_root=projects_root)

    assert result == projects_root / "project-1" / "chapter.tex"


@pytest.mark.parametrize(
    "file_path",
    [
        "../project-2/secret.tex",
        "../../etc/passwd",
        "/etc/passwd",
        "C:/Windows/system.ini",
        "",
    ],
)
def test_invalid_file_path(projects_root: Path, file_path: str) -> None:
    with pytest.raises(ValueError):
        resolve_project_file("project-1", file_path, projects_root=projects_root)


@pytest.mark.parametrize("project_id", ["", ".", "..", "../project-2", "/tmp"])
def test_invalid_project_id(projects_root: Path, project_id: str) -> None:
    with pytest.raises(ValueError):
        resolve_project_file(project_id, "chapter.tex", projects_root=projects_root)


def test_symlink_escape(projects_root: Path) -> None:
    link = projects_root / "project-1" / "link.tex"
    link.symlink_to(projects_root / "project-2" / "secret.tex")

    with pytest.raises(ValueError):
        resolve_project_file("project-1", "link.tex", projects_root=projects_root)


def test_project_directory_symlink(projects_root: Path) -> None:
    link = projects_root / "project-3"
    link.symlink_to(projects_root / "project-2", target_is_directory=True)

    with pytest.raises(ValueError):
        resolve_project_file("project-3", "secret.tex", projects_root=projects_root)


def test_missing_file(projects_root: Path) -> None:
    with pytest.raises(FileNotFoundError):
        resolve_project_file("project-1", "missing.tex", projects_root=projects_root)

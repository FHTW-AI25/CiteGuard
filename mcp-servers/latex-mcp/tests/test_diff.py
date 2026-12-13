import subprocess
from pathlib import Path

import pytest

from latex_mcp.diff import generate_latex_diff
from latex_mcp.paths import resolve_project_file

ORIGINAL = (
    "\\section{Results}\nEnergy consumption decreased by 30\\%.\nFurther research is required.\n"
)


@pytest.fixture
def project(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Path:
    directory = tmp_path / "project-1"
    directory.mkdir()

    (directory / "chapter.tex").write_text(
        ORIGINAL,
        encoding="utf-8",
    )

    def resolve(project_id: str, file_path: str) -> Path:
        return resolve_project_file(
            project_id,
            file_path,
            projects_root=tmp_path,
        )

    monkeypatch.setattr(
        "latex_mcp.diff.resolve_project_file",
        resolve,
    )

    return directory


def test_generate_diff(project: Path) -> None:
    result = generate_latex_diff(
        "project-1",
        "chapter.tex",
        2,
        2,
        r"Energy consumption decreased by 20\%.",
    )

    assert "--- a/chapter.tex" in result
    assert "+++ b/chapter.tex" in result
    assert r"-Energy consumption decreased by 30\%." in result
    assert r"+Energy consumption decreased by 20\%." in result


def test_original_file_is_unchanged(project: Path) -> None:
    generate_latex_diff(
        "project-1",
        "chapter.tex",
        2,
        2,
        "Replacement text.",
    )

    assert (project / "chapter.tex").read_text() == ORIGINAL


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (0, 1),
        (-1, 1),
        (3, 2),
        (1, 10),
    ],
)
def test_invalid_line_range(
    project: Path,
    start: int,
    end: int,
) -> None:
    with pytest.raises(ValueError, match="Invalid line range"):
        generate_latex_diff(
            "project-1",
            "chapter.tex",
            start,
            end,
            "Replacement",
        )


def test_multiline_replacement(project: Path) -> None:
    result = generate_latex_diff(
        "project-1",
        "chapter.tex",
        2,
        2,
        "First replacement line.\nSecond replacement line.",
    )

    assert "+First replacement line." in result
    assert "+Second replacement line." in result


def test_delete_line(project: Path) -> None:
    result = generate_latex_diff(
        "project-1",
        "chapter.tex",
        2,
        2,
        "",
    )

    assert r"-Energy consumption decreased by 30\%." in result


def test_reject_unsafe_path(project: Path) -> None:
    with pytest.raises(ValueError):
        generate_latex_diff(
            "project-1",
            "../chapter.tex",
            1,
            1,
            "Replacement",
        )


def test_diff_applies_cleanly(project: Path) -> None:
    result = generate_latex_diff(
        "project-1",
        "chapter.tex",
        2,
        2,
        r"Energy consumption decreased by 20\%.",
    )

    subprocess.run(
        ["git", "apply", "--check", "-"],
        input=result,
        text=True,
        cwd=project,
        check=True,
        capture_output=True,
    )

    subprocess.run(
        ["git", "apply", "-"],
        input=result,
        text=True,
        cwd=project,
        check=True,
        capture_output=True,
    )

    expected = ORIGINAL.replace("30", "20")

    assert (project / "chapter.tex").read_text() == expected

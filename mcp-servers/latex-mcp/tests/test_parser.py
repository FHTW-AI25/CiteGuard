from pathlib import Path

import pytest

from latex_mcp.parser import (
    clean_text,
    extract_cite_keys,
    parse_latex_section,
    parse_segments,
    select_section,
    strip_comment,
    strip_styling,
)


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("Hello world", "Hello world"),
        ("Hello % comment", "Hello "),
        ("% full comment", ""),
        (r"Efficiency is 20\%.", r"Efficiency is 20\%."),
        (r"20\% improvement % comment", r"20\% improvement "),
    ],
)
def test_strip_comment(line: str, expected: str) -> None:
    assert strip_comment(line) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (r"\cite{smith2024}", ["smith2024"]),
        (r"\citep{smith2024}", ["smith2024"]),
        (r"\citet{smith2024}", ["smith2024"]),
        (r"\cite{smith2024, jones2023}", ["smith2024", "jones2023"]),
        (r"\citep[p. 12]{smith2024}", ["smith2024"]),
        (r"\citep[see][p. 12]{smith2024}", ["smith2024"]),
        (r"\cite{a} and \citet{b}", ["a", "b"]),
        ("Text without citations.", []),
    ],
)
def test_extract_cite_keys(text: str, expected: list[str]) -> None:
    assert extract_cite_keys(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (r"\textbf{Important}", "Important"),
        (r"\textit{Energy}", "Energy"),
        (r"\emph{Efficiency}", "Efficiency"),
        (r"\underline{Result}", "Result"),
        (r"\texttt{code}", "code"),
        (r"\textbf{\emph{Important}}", "Important"),
        (r"\textbf{Energy} is \emph{important}.", "Energy is important."),
        ("Plain text.", "Plain text."),
    ],
)
def test_strip_styling(text: str, expected: str) -> None:
    assert strip_styling(text) == expected


def test_clean_text() -> None:
    text = (
        r"\textbf{Energy efficiency} is important "
        r"\cite{smith2024}. % Ignore this comment"
    )

    assert clean_text(text) == (
        "Energy efficiency is important.",
        ["smith2024"],
    )


def test_clean_multiline_text() -> None:
    text = (
        "Previous studies\n"
        r"report improvements \citep{smith2024,jones2023}."
    )

    assert clean_text(text) == (
        "Previous studies report improvements.",
        ["smith2024", "jones2023"],
    )


def test_parse_segments() -> None:
    source = (
        "\\section{Introduction}\n"
        "\n"
        "Energy consumption is increasing.\n"
        "Buildings consume significant energy.\n"
        "\n"
        "Recent studies suggest improvements\n"
        "\\cite{smith2024}.\n"
    )

    segments = parse_segments(source)

    assert len(segments) == 2

    assert segments[0].line_start == 3
    assert segments[0].line_end == 4
    assert segments[0].cite_keys == []
    assert segments[0].text == (
        "Energy consumption is increasing. Buildings consume significant energy."
    )

    assert segments[1].line_start == 6
    assert segments[1].line_end == 7
    assert segments[1].cite_keys == ["smith2024"]
    assert segments[1].text == "Recent studies suggest improvements."


def test_parse_segments_preserves_line_numbers() -> None:
    source = "% This is a comment\n\n\\section{Results}\n\n\\textbf{Energy efficiency} improved.\n"

    segments = parse_segments(source)

    assert len(segments) == 1
    assert segments[0].line_start == 5
    assert segments[0].line_end == 5
    assert segments[0].text == "Energy efficiency improved."


def test_parse_empty_source() -> None:
    assert parse_segments("") == []


def test_select_section() -> None:
    source = (
        "\\section{Introduction}\n"
        "Introduction text.\n"
        "\\section{Methods}\n"
        "Methods text.\n"
        "\\section{Results}\n"
        "Results text.\n"
    )

    segments = parse_segments(select_section(source, "Methods"))

    assert len(segments) == 1
    assert segments[0].text == "Methods text."
    assert segments[0].line_start == 4
    assert segments[0].line_end == 4


def test_select_section_includes_subsections() -> None:
    source = (
        "\\section{Methods}\n"
        "Methods text.\n"
        "\\subsection{Data Collection}\n"
        "Data collection text.\n"
        "\\section{Results}\n"
        "Results text.\n"
    )

    segments = parse_segments(select_section(source, "Methods"))

    assert len(segments) == 2
    assert segments[0].text == "Methods text."
    assert segments[1].text == "Data collection text."
    assert segments[1].line_start == 4


def test_select_missing_section() -> None:
    source = "\\section{Introduction}\nIntroduction text."

    with pytest.raises(ValueError, match="Section not found"):
        select_section(source, "Results")


def test_parse_latex_section(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = tmp_path / "project-1"
    project.mkdir()

    chapter = project / "chapter.tex"
    chapter.write_text(
        "\\section{Introduction}\n"
        "Introduction text.\n"
        "\\section{Results}\n"
        "\\textbf{Energy efficiency} improved "
        "\\cite{smith2024}.\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        "latex_mcp.parser.resolve_project_file",
        lambda project_id, file_path: tmp_path / project_id / file_path,
    )

    segments = parse_latex_section(
        project_id="project-1",
        file_path="chapter.tex",
        section_heading="Results",
    )

    assert len(segments) == 1
    assert segments[0].text == "Energy efficiency improved."
    assert segments[0].cite_keys == ["smith2024"]
    assert segments[0].line_start == 4
    assert segments[0].line_end == 4

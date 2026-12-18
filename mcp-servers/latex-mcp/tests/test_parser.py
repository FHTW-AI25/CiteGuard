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

    assert len(segments) == 3

    assert segments[0].line_start == 3
    assert segments[0].line_end == 3
    assert segments[0].text == "Energy consumption is increasing."
    assert segments[0].cite_keys == []

    assert segments[1].line_start == 4
    assert segments[1].line_end == 4
    assert segments[1].text == "Buildings consume significant energy."
    assert segments[1].cite_keys == []

    assert segments[2].line_start == 6
    assert segments[2].line_end == 7
    assert segments[2].cite_keys == ["smith2024"]
    assert segments[2].text == "Recent studies suggest improvements."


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


def test_adjacent_claims_keep_separate_citations() -> None:
    source = (
        "First claim \\cite{paper1}.\nSecond claim \\citep{paper2}.\nThird claim \\citet{paper3}.\n"
    )

    segments = parse_segments(source)

    assert len(segments) == 3

    for index, segment in enumerate(segments, start=1):
        assert segment.line_start == index
        assert segment.line_end == index
        assert segment.cite_keys == [f"paper{index}"]


def test_optional_heading_argument() -> None:
    source = (
        "\\section[Short]{Long Title}\n"
        "First claim \\cite{paper1}.\n"
        "\\section{Next Section}\n"
        "Second claim.\n"
    )

    segments = parse_segments(source)
    assert len(segments) == 2

    selected = parse_segments(select_section(source, "Long Title"))

    assert len(selected) == 1
    assert selected[0].text == "First claim."
    assert selected[0].line_start == 2
    assert selected[0].cite_keys == ["paper1"]


def test_ignore_labels() -> None:
    source = "\\section{Results}\n\\label{sec:results}\nA scientific claim \\cite{paper1}.\n"

    segments = parse_segments(source)

    assert len(segments) == 1
    assert segments[0].text == "A scientific claim."
    assert segments[0].line_start == 3


def test_dev_thesis_golden() -> None:
    root = Path(__file__).resolve().parents[3]
    chapter = root / "samples" / "dev-thesis" / "chapter.tex"

    segments = parse_segments(chapter.read_text(encoding="utf-8"))

    expected = {
        11: ["lewis2020rag"],
        12: [],
        13: [],
        18: [],
        19: [],
        24: [],
        25: ["karpukhin2020dpr"],
        26: ["karpukhin2020dpr"],
        27: ["karpukhin2020dpr"],
        29: ["guu2020realm"],
        30: ["guu2020realm"],
        31: ["karpukhin2020dpr"],
        36: ["izacard2021fid"],
        37: ["izacard2021fid"],
        38: ["izacard2021fid"],
        40: ["borgeaud2022retro"],
        41: ["borgeaud2022retro"],
        42: ["borgeaud2022retro"],
        47: ["izacard2022atlas"],
        48: ["izacard2022atlas"],
        49: ["izacard2022atlas"],
        51: [],
        52: ["ram2023incontext"],
        53: ["shi2023replug"],
        54: ["shi2023replug"],
        55: ["shi2023replug"],
        56: [],
        61: ["trivedi2023ircot"],
        62: ["trivedi2023ircot"],
        63: ["trivedi2023ircot"],
        65: ["jiang2023flare"],
        66: ["jiang2023flare"],
        68: ["asai2023selfrag"],
        69: ["asai2023selfrag"],
        70: ["jeong2024adaptiverag"],
        71: ["asai2023selfrag", "jeong2024adaptiverag"],
        76: ["karpukhin2020dpr", "izacard2021fid"],
        77: [],
        78: ["ram2023incontext", "shi2023replug"],
        79: [],
    }

    assert len(segments) == len(expected)

    assert [(segment.line_start, segment.line_end, segment.cite_keys) for segment in segments] == [
        (line, line, keys) for line, keys in expected.items()
    ]

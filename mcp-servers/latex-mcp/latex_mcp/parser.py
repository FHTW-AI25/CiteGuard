import re

from citeguard_contracts.mcp import RawSegment
from latex_mcp.paths import resolve_project_file


def strip_comment(line: str) -> str:
    """Remove LaTeX comments while preserving escaped percent signs."""
    match = re.search(r"(?<!\\)(?:\\\\)*%", line)
    return line[: match.end() - 1] if match else line


CITATION_PATTERN = re.compile(r"\\(?:cite|citep|citet)\*?(?:\s*\[[^\]]*\]){0,2}\s*\{([^{}]+)\}")

STYLING_PATTERN = re.compile(r"\\(?:textbf|textit|emph|underline|texttt|textnormal)\{([^{}]*)\}")

SECTION_PATTERN = re.compile(
    r"\\(chapter|section|subsection|subsubsection)\*?"
    r"\s*(?:\[[^\]]*\]\s*)?\{([^{}]+)\}"
)

LABEL_PATTERN = re.compile(r"\\label\s*\{[^{}]*\}")

HEADING_LEVELS = {
    "chapter": 0,
    "section": 1,
    "subsection": 2,
    "subsubsection": 3,
}


def extract_cite_keys(text: str) -> list[str]:
    """Extract citation keys from LaTeX citation commands."""
    keys: list[str] = []

    for match in CITATION_PATTERN.finditer(text):
        keys.extend(key.strip() for key in match.group(1).split(",") if key.strip())

    return keys


def strip_styling(text: str) -> str:
    """Remove common styling commands while preserving their content."""
    while STYLING_PATTERN.search(text):
        text = STYLING_PATTERN.sub(r"\1", text)

    return text


def clean_text(text: str) -> tuple[str, list[str]]:
    """Clean LaTeX text and extract its citation keys."""
    text = "\n".join(strip_comment(line) for line in text.splitlines())

    cite_keys = extract_cite_keys(text)
    text = CITATION_PATTERN.sub("", text)
    text = LABEL_PATTERN.sub("", text)
    text = strip_styling(text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+([.,;:!?])", r"\1", text)

    return text, cite_keys


def parse_segments(source: str) -> list[RawSegment]:
    """Extract claim segments while preserving source line spans."""
    segments: list[RawSegment] = []
    buffer: list[str] = []
    line_start = 0
    line_end = 0

    def flush() -> None:
        if not buffer:
            return

        text, cite_keys = clean_text("\n".join(buffer))

        if text:
            segments.append(
                RawSegment(
                    text=text,
                    cite_keys=cite_keys,
                    line_start=line_start,
                    line_end=line_end,
                )
            )

        buffer.clear()

    for number, line in enumerate(source.splitlines(), start=1):
        content = strip_comment(line).strip()

        if SECTION_PATTERN.match(content):
            flush()
            continue

        if not content:
            if not line.strip():
                flush()
            continue

        if LABEL_PATTERN.fullmatch(content):
            continue

        if not buffer:
            line_start = number

        buffer.append(content)
        line_end = number

        text, _ = clean_text("\n".join(buffer))

        if text.endswith((".", "!", "?")):
            flush()

    flush()

    return segments


def select_section(source: str, section_heading: str) -> str:
    """Select a section while preserving original line numbers."""
    lines = source.splitlines()
    start: int | None = None
    level = 0

    for index, line in enumerate(lines):
        match = SECTION_PATTERN.match(strip_comment(line).strip())

        if not match:
            continue

        current_level = HEADING_LEVELS[match.group(1)]
        heading = match.group(2).strip()

        if start is None:
            if heading == section_heading:
                start = index
                level = current_level
        elif current_level <= level:
            return "\n".join([""] * start + lines[start:index])

    if start is None:
        raise ValueError(f"Section not found: {section_heading}")

    return "\n".join([""] * start + lines[start:])


def parse_latex_section(
    project_id: str,
    file_path: str,
    section_heading: str | None = None,
) -> list[RawSegment]:
    """Read and parse a LaTeX file within the permitted project directory."""
    path = resolve_project_file(project_id, file_path)
    source = path.read_text(encoding="utf-8")

    if section_heading is not None:
        source = select_section(source, section_heading)

    return parse_segments(source)

from difflib import unified_diff

from citeguard_contracts.mcp import UnifiedDiff
from latex_mcp.paths import resolve_project_file


def generate_latex_diff(
    project_id: str,
    file_path: str,
    line_start: int,
    line_end: int,
    replacement: str,
) -> UnifiedDiff:
    """Generate a unified diff without modifying the source file."""
    path = resolve_project_file(project_id, file_path)

    source = path.read_bytes().decode("utf-8")
    original_lines = source.splitlines(keepends=True)

    if not 1 <= line_start <= line_end <= len(original_lines):
        raise ValueError("Invalid line range")

    replacement_lines = replacement.splitlines(keepends=True)

    if replacement_lines and not replacement_lines[-1].endswith("\n"):
        replacement_lines[-1] += "\n"

    modified_lines = (
        original_lines[: line_start - 1] + replacement_lines + original_lines[line_end:]
    )

    diff = unified_diff(
        original_lines,
        modified_lines,
        fromfile=f"a/{file_path}",
        tofile=f"b/{file_path}",
    )

    result: list[str] = []

    for line in diff:
        result.append(line)

        if not line.endswith("\n"):
            result.append("\n\\ No newline at end of file\n")

    return "".join(result)

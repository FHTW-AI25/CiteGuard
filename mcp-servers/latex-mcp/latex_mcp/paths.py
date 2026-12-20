from pathlib import Path, PureWindowsPath

PROJECTS_ROOT = Path("/data/projects")


def resolve_project_file(
    project_id: str,
    file_path: str,
    *,
    projects_root: Path = PROJECTS_ROOT,
) -> Path:
    """Resolve an existing file within the permitted project directory."""
    if (
        not project_id
        or project_id in {".", ".."}
        or "/" in project_id
        or "\\" in project_id
        or "\x00" in project_id
    ):
        raise ValueError("Invalid project ID")

    relative_path = Path(file_path)

    if (
        not file_path
        or relative_path.is_absolute()
        or PureWindowsPath(file_path).drive
        or ".." in relative_path.parts
        or "\\" in file_path
        or "\x00" in file_path
    ):
        raise ValueError("Invalid file path")

    project_dir = projects_root.resolve() / project_id

    if project_dir.resolve() != project_dir:
        raise ValueError("Project directory must not be a symlink")

    resolved_path = (project_dir / relative_path).resolve()

    if not resolved_path.is_relative_to(project_dir):
        raise ValueError("File path escapes the project directory")

    if not resolved_path.is_file():
        raise FileNotFoundError("Project file not found")

    return resolved_path

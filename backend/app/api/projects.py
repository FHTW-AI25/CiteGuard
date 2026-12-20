"""Project routes (TDD §7.1): create, list and read the signed-in user's projects."""

import unicodedata
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, status
from pydantic import AfterValidator, BaseModel, StringConstraints

from app.api.errors import Problem
from app.auth.ownership import OwnedProject
from app.auth.session import CurrentUser
from app.db.base import generate_uuidv7
from app.db.models import Project
from app.db.repositories import ProjectRepository
from app.db.session import Session

MAX_TITLE_LENGTH = 200


def _no_control_characters(value: str) -> str:
    # PostgreSQL cannot store NUL in text, and a title is a single line.
    if any(unicodedata.category(c) == "Cc" for c in value):
        raise ValueError("must not contain control characters")
    return value


Title = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TITLE_LENGTH),
    AfterValidator(_no_control_characters),
]


class ProjectCreate(BaseModel):
    title: Title


class ProjectOut(BaseModel):
    id: UUID
    title: str
    created_at: datetime

    @classmethod
    def of(cls, project: Project) -> "ProjectOut":
        return cls(id=project.id, title=project.title, created_at=project.created_at)


UNAUTHORIZED: dict[int | str, dict[str, Any]] = {
    401: {"model": Problem, "description": "Not signed in"}
}
NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {"model": Problem, "description": "No such project, or it belongs to another user"}
}

router = APIRouter(prefix="/projects", tags=["projects"], responses=UNAUTHORIZED)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_project(body: ProjectCreate, user: CurrentUser, session: Session) -> ProjectOut:
    """Create a project and reserve its LightRAG workspace.

    The workspace is a name that scopes rows and graph nodes. LightRAG creates
    both when the first paper is ingested, so there is nothing to set up here.
    """
    project_id = generate_uuidv7()
    project = await ProjectRepository(session).add(
        Project(
            id=project_id,
            owner_id=user.id,
            title=body.title,
            lightrag_workspace=str(project_id),
        )
    )
    await session.commit()
    return ProjectOut.of(project)


@router.get("")
async def list_projects(user: CurrentUser, session: Session) -> list[ProjectOut]:
    """The signed-in user's projects, newest first."""
    projects = await ProjectRepository(session).list_owned(user.id)
    return [ProjectOut.of(project) for project in projects]


@router.get("/{project_id}", responses=NOT_FOUND)
async def get_project(project: OwnedProject) -> ProjectOut:
    return ProjectOut.of(project)

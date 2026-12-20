"""Project authorization: the `require_project_owner` dependency (TDD §8).

Every route below `/projects/{project_id}` takes `OwnedProject`, either as a
parameter or through `dependencies=[Depends(require_project_owner)]`.
"""

from typing import Annotated

from fastapi import Depends
from pydantic import UUID7

from app.api.errors import NotFoundError
from app.auth.session import CurrentUser
from app.db.models import Project
from app.db.repositories import ProjectRepository
from app.db.session import Session


async def require_project_owner(project_id: UUID7, user: CurrentUser, session: Session) -> Project:
    """The project in the path if the signed-in user owns it, or 404.

    Another user's project answers exactly like one that does not exist, so a
    response never confirms that an ID is in use.
    """
    project = await ProjectRepository(session).get_owned(project_id, user.id)
    if project is None:
        raise NotFoundError("No project with this ID")
    return project


OwnedProject = Annotated[Project, Depends(require_project_owner)]

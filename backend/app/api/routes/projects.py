from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.api.deps import (
    get_accessible_project,
    get_current_user,
    require_project_editor,
    require_project_manager,
)
from app.core.database import get_db
from app.models.project import Project
from app.models.user import User
from app.schemas.project import (
    ProjectCreate,
    ProjectMemberAdd,
    ProjectMemberRead,
    ProjectMemberUpdate,
    ProjectRead,
    ProjectUpdate,
)
from app.schemas.project_health import ProjectHealthRead
from app.schemas.project_template import TemplateDiffRead
from app.services import projects as service
from app.services import templates as template_service
from app.services.authz import bulk_project_roles, get_project_role
from app.services.gate_notify import sync_gate_notification
from app.services.project_health import compute_project_health
from app.models.project_member import ProjectMember

router = APIRouter(prefix="/projects", tags=["projects"])


def _to_read(db: Session, user: User, project: Project) -> ProjectRead:
    """Serialize a Project ORM row and stamp the caller's effective role."""
    data = ProjectRead.model_validate(project)
    data.my_role = get_project_role(db, user, project)
    return data


@router.get("", response_model=list[ProjectRead], summary="List visible projects")
def list_projects(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[ProjectRead]:
    projects = service.list_projects(db, user)
    roles = bulk_project_roles(db, user, projects)
    return [
        ProjectRead.model_validate(p).model_copy(update={"my_role": roles.get(p.id)})
        for p in projects
    ]


@router.post(
    "",
    response_model=ProjectRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create project",
)
def create_project(
    payload: ProjectCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectRead:
    project = service.create_project(db, user, payload)
    return _to_read(db, user, project)


@router.get("/{project_id}", response_model=ProjectRead, summary="Get project")
def get_project(
    project: Project = Depends(get_accessible_project),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectRead:
    return _to_read(db, user, project)


@router.put("/{project_id}", response_model=ProjectRead, summary="Update project")
def update_project(
    payload: ProjectUpdate,
    project: Project = Depends(require_project_editor),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectRead:
    updated = service.update_project(db, project, payload)
    return _to_read(db, user, updated)


@router.delete(
    "/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete project",
)
def delete_project(
    project: Project = Depends(require_project_manager),
    db: Session = Depends(get_db),
) -> Response:
    service.delete_project(db, project)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{project_id}/template-diff",
    response_model=TemplateDiffRead,
    summary="Diff a template-instantiated project against its source template",
)
def get_template_diff(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> TemplateDiffRead:
    return template_service.template_diff(db, project.id)


# ---- Sprint 22: member management (owner / org admin / superuser) ------------


@router.get(
    "/{project_id}/members",
    response_model=list[ProjectMemberRead],
    summary="List project members",
)
def list_members(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> list[ProjectMember]:
    return service.list_members(db, project)


@router.post(
    "/{project_id}/members",
    response_model=ProjectMemberRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a project member by email",
)
def add_member(
    payload: ProjectMemberAdd,
    project: Project = Depends(require_project_manager),
    db: Session = Depends(get_db),
) -> ProjectMember:
    return service.add_member(db, project, payload.email, payload.role)


@router.patch(
    "/{project_id}/members/{user_id}",
    response_model=ProjectMemberRead,
    summary="Change a member's role",
)
def update_member_role(
    user_id: str,
    payload: ProjectMemberUpdate,
    project: Project = Depends(require_project_manager),
    db: Session = Depends(get_db),
) -> ProjectMember:
    return service.update_member_role(db, project, user_id, payload.role)


@router.delete(
    "/{project_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a project member",
)
def remove_member(
    user_id: str,
    project: Project = Depends(require_project_manager),
    db: Session = Depends(get_db),
) -> Response:
    service.remove_member(db, project, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{project_id}/health",
    response_model=ProjectHealthRead,
    summary="Project health score + release gate (P4)",
)
def get_project_health(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> ProjectHealthRead:
    health = compute_project_health(db, project)
    sync_gate_notification(db, project, health)
    return ProjectHealthRead(**health)

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.api.deps import (
    get_accessible_project,
    require_project_editor,
)
from app.core.database import get_db
from app.models.project import Project
from app.schemas.change_management import (
    ChangeCreate,
    ChangeRead,
    RequirementVersionRead,
)
from app.services import change_management as service
from app.models.change_request import ChangeRequest
from app.models.requirement_version import RequirementVersion

router = APIRouter(tags=["change-management"])


@router.get(
    "/projects/{project_id}/changes",
    response_model=list[ChangeRead],
    summary="List change requests (Sprint 18 B)",
)
def list_changes(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> list[ChangeRequest]:
    return service.list_change_requests(db, project.id)


@router.post(
    "/projects/{project_id}/changes",
    response_model=ChangeRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a change request with impact snapshot",
)
def create_change(
    payload: ChangeCreate,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> ChangeRequest:
    return service.create_change_request(db, project.id, payload)


@router.get(
    "/projects/{project_id}/changes/versions/recent",
    response_model=list[RequirementVersionRead],
    summary="Recent requirement version snapshots across the project",
)
def recent_versions(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> list[RequirementVersion]:
    return service.list_recent_versions(db, project.id)


@router.get(
    "/projects/{project_id}/changes/{cr_id}",
    response_model=ChangeRead,
    summary="Get change request",
)
def get_change(
    cr_id: str,
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> ChangeRequest:
    return service.get_change_request(db, project.id, cr_id)


@router.post(
    "/projects/{project_id}/changes/{cr_id}/impact",
    response_model=dict,
    summary="Recompute change impact snapshot",
)
def recompute_impact(
    cr_id: str,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> dict:
    item = service.get_change_request(db, project.id, cr_id)
    return service.analyze_impact(db, project.id, item.target_requirement_id)


@router.post(
    "/projects/{project_id}/changes/{cr_id}/approve",
    response_model=ChangeRead,
    summary="Approve a change request (applies changes + version snapshot)",
)
def approve_change(
    cr_id: str,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> ChangeRequest:
    return service.approve_change(db, project.id, cr_id)


@router.post(
    "/projects/{project_id}/changes/{cr_id}/reject",
    response_model=ChangeRead,
    summary="Reject a change request",
)
def reject_change(
    cr_id: str,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> ChangeRequest:
    return service.reject_change(db, project.id, cr_id)


@router.delete(
    "/projects/{project_id}/changes/{cr_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a change request",
)
def delete_change(
    cr_id: str,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> Response:
    item = service.get_change_request(db, project.id, cr_id)
    service.delete_change_request(db, item)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/projects/{project_id}/requirements/{requirement_id}/versions",
    response_model=list[RequirementVersionRead],
    summary="List requirement version history",
)
def requirement_versions(
    requirement_id: str,
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> list[RequirementVersion]:
    return service.list_requirement_versions(db, project.id, requirement_id)

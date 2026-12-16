from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_accessible_project, require_project_editor, get_current_user
from app.core.database import get_db
from app.models.project import Project
from app.schemas.requirement import RequirementBatchReview, RequirementCreate, RequirementRead, RequirementUpdate
from app.services import requirements as service
from app.models.requirement import Requirement
from app.models.user import User
from app.services import requirement_review

router = APIRouter(prefix="/projects/{project_id}/requirements", tags=["requirements"])


@router.get("", response_model=list[RequirementRead], summary="List requirements")
def list_requirements(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> list[Requirement]:
    return service.list_requirements(db, project.id)


@router.post(
    "",
    response_model=RequirementRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create requirement manually",
)
def create_requirement(
    payload: RequirementCreate,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> Requirement:
    return service.create_requirement(db, project.id, payload)


@router.post(
    "/analyze",
    response_model=list[RequirementRead],
    status_code=status.HTTP_201_CREATED,
    summary="Analyze customer inputs and propose requirements (spec table 13)",
)
def analyze_requirements(
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> list[Requirement]:
    from app.agents.requirement_agent import run_requirement_agent

    return run_requirement_agent(db, project.id).created


@router.post("/demo-import/{scene}")
def demo_import(scene: str, project: Project = Depends(require_project_editor),
                user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    from app.services.demo_scenarios import import_scene
    return import_scene(db, project.id, scene, user.id)


@router.get("/review-report")
def review_report(compact: bool = False, timed: bool = False, project: Project = Depends(get_accessible_project), db: Session = Depends(get_db)) -> dict:
    from time import perf_counter
    started = perf_counter()
    result = requirement_review.report(db, project.id)
    if compact:
        for value in result.values():
            value['related_total'] = len(value['related'])
            value['related'] = value['related'][:20]
    if timed:
        return {'risks': result, 'elapsed_ms': round((perf_counter() - started) * 1000, 1)}
    return result


@router.get("/review-history")
def review_history(project: Project = Depends(get_accessible_project), db: Session = Depends(get_db)) -> list:
    return requirement_review.history(db, project.id)


@router.post("/batch-review")
def batch_review(payload: RequirementBatchReview, project: Project = Depends(require_project_editor),
                 user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    return requirement_review.batch(db, project.id, user.id, payload)


@router.get(
    "/{requirement_id}", response_model=RequirementRead, summary="Get requirement"
)
def get_requirement(
    requirement_id: str,
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> Requirement:
    return service.get_requirement(db, project.id, requirement_id)


@router.put(
    "/{requirement_id}", response_model=RequirementRead, summary="Update requirement"
)
def update_requirement(
    requirement_id: str,
    payload: RequirementUpdate,
    project: Project = Depends(require_project_editor),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Requirement:
    return service.update_requirement(db, project.id, requirement_id, payload, user.id)


@router.post(
    "/{requirement_id}/confirm",
    response_model=RequirementRead,
    summary="Confirm requirement (spec table 13)",
)
def confirm_requirement(
    requirement_id: str,
    project: Project = Depends(require_project_editor),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Requirement:
    return service.set_status(db, project.id, requirement_id, "confirmed", user.id)


@router.post(
    "/{requirement_id}/reject",
    response_model=RequirementRead,
    summary="Reject requirement",
)
def reject_requirement(
    requirement_id: str,
    project: Project = Depends(require_project_editor),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Requirement:
    return service.set_status(db, project.id, requirement_id, "rejected", user.id)


@router.delete(
    "/{requirement_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete requirement",
)
def delete_requirement(
    requirement_id: str,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> Response:
    item = service.get_requirement(db, project.id, requirement_id)
    service.delete_requirement(db, item)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

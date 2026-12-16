from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_accessible_project, require_project_editor
from app.core.database import get_db
from app.models.project import Project
from app.schemas.risk import RiskCreate, RiskRead, RiskUpdate
from app.services import risks as service
from app.models.risk import Risk

router = APIRouter(prefix="/projects/{project_id}/risks", tags=["risks"])


@router.get("", response_model=list[RiskRead], summary="List risks")
def list_risks(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> list[Risk]:
    return service.list_risks(db, project.id)


@router.post(
    "",
    response_model=RiskRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create risk manually",
)
def create_risk(
    payload: RiskCreate,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> Risk:
    return service.create_risk(db, project.id, payload)


@router.post(
    "/generate",
    response_model=list[RiskRead],
    status_code=status.HTTP_201_CREATED,
    summary="Generate risk candidates from inputs",
)
def generate_risks(
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> list[Risk]:
    return service.generate_risks(db, project.id)


@router.put("/{risk_id}", response_model=RiskRead, summary="Update risk")
def update_risk(
    risk_id: str,
    payload: RiskUpdate,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> Risk:
    return service.update_risk(db, project.id, risk_id, payload)


@router.delete(
    "/{risk_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete risk",
)
def delete_risk(
    risk_id: str,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> Response:
    item = service.get_risk(db, project.id, risk_id)
    service.delete_risk(db, item)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

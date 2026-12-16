from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_accessible_project
from app.core.database import get_db
from app.models.project import Project
from app.services import architecture_graph as service

router = APIRouter(prefix="/projects/{project_id}", tags=["architecture"])


@router.get(
    "/architecture-graph",
    summary="Layered architecture graph data (Sprint 18 C)",
)
def architecture_graph(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> dict:
    return service.get_architecture_graph(db, project.id)


@router.get(
    "/review-trend",
    summary="Review score series for trend chart (Sprint 18 C)",
)
def review_trend(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> dict:
    return service.get_review_trend(db, project.id)

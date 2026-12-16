from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_accessible_project, require_project_editor
from app.core.database import get_db
from app.models.project import Project
from app.schemas.ai_design import AIDesignRead, AIDesignUpdate
from app.services import ai_design_service as service
from app.models.ai_design import AIDesign

router = APIRouter(prefix="/projects/{project_id}/ai-design", tags=["ai-design"])


@router.get(
    "",
    response_model=AIDesignRead | None,
    summary="Get AI design (spec §8, kept separate from app blueprint)",
)
def get_ai_design(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> AIDesign | None:
    return service.get_ai_design(db, project.id)


@router.post(
    "/generate",
    response_model=AIDesignRead,
    summary="Generate AI architecture design decisions (spec §8)",
)
def generate_ai_design(
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> AIDesign:
    return service.generate_ai_design(db, project.id)


@router.put(
    "",
    response_model=AIDesignRead,
    summary="Update AI design",
)
def update_ai_design(
    payload: AIDesignUpdate,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> AIDesign:
    return service.update_ai_design(db, project.id, payload)

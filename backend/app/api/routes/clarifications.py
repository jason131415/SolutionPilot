from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_accessible_project, require_project_editor
from app.core.database import get_db
from app.models.project import Project
from app.schemas.clarification import (
    ClarificationAnswer,
    ClarificationCreate,
    ClarificationRead,
)
from app.services import clarifications as service
from app.models.clarification import Clarification

router = APIRouter(prefix="/projects/{project_id}/clarifications", tags=["clarifications"])


@router.get("", response_model=list[ClarificationRead], summary="List clarifications")
def list_clarifications(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> list[Clarification]:
    return service.list_clarifications(db, project.id)


@router.post(
    "",
    response_model=ClarificationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create clarification manually",
)
def create_clarification(
    payload: ClarificationCreate,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> Clarification:
    return service.create_clarification(db, project.id, payload)


@router.post(
    "/generate",
    response_model=list[ClarificationRead],
    status_code=status.HTTP_201_CREATED,
    summary="Generate customer question list (spec §6.1 / table 13)",
)
def generate_clarifications(
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> list[ClarificationRead]:
    # A04: same LLM-first path as the pipeline (Clarification Agent + rule fallback)
    from app.agents.clarification_agent import run_clarification_agent

    return run_clarification_agent(db, project.id).created


@router.post(
    "/{clarification_id}/answer",
    response_model=ClarificationRead,
    summary="Answer clarification (spec table 13)",
)
def answer_clarification(
    clarification_id: str,
    payload: ClarificationAnswer,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> Clarification:
    return service.answer_clarification(db, project.id, clarification_id, payload)


@router.delete(
    "/{clarification_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete clarification",
)
def delete_clarification(
    clarification_id: str,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> Response:
    item = service.get_clarification(db, project.id, clarification_id)
    service.delete_clarification(db, item)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

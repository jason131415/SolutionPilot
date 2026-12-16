from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import (
    EDITOR_ROLES,
    can_access_project,
    get_accessible_project,
    get_current_user,
    get_project_role,
    require_project_editor,
)
from app.core.database import get_db
from app.models.project import Project
from app.models.user import User
from app.schemas.clarification import ClarificationRead
from app.schemas.review import ClarifyFindingRequest, ReviewRead
from app.services import reviews as service
from app.models.clarification import Clarification
from app.models.review import Review

router = APIRouter(tags=["review"])


def get_review_project(
    review_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Project:
    """Resolve a review's project and check visibility (404 without leaking)."""
    review = service.get_review(db, review_id)
    project = db.get(Project, review.project_id)
    if project is None or not can_access_project(db, user, project):
        raise HTTPException(status_code=404, detail="Review not found")
    return project


def _require_review_editor(
    review_project: Project = Depends(get_review_project),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Project:
    role = get_project_role(db, user, review_project)
    if role not in EDITOR_ROLES:
        raise HTTPException(status_code=403, detail="Insufficient project permissions")
    return review_project


@router.post(
    "/projects/{project_id}/review",
    response_model=ReviewRead,
    status_code=status.HTTP_201_CREATED,
    summary="Run Solution Reviewer (spec §10, table 13)",
)
def create_review(
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> ReviewRead:
    # A04: single entry — LLM-first Reviewer with explicit rule-engine fallback
    # (records an AgentRun for both paths) instead of bypassing the Agent.
    from app.agents.review_agent import run_review_agent

    result = run_review_agent(db, project.id)
    return result.review


@router.get(
    "/projects/{project_id}/reviews",
    response_model=list[ReviewRead],
    summary="List review history (newest first)",
)
def list_reviews(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> list[Review]:
    return service.list_reviews(db, project.id)


@router.get(
    "/projects/{project_id}/review-gate",
    summary="Review → downstream quality gate state (RC4-B1 P0-Q5)",
)
def review_gate_state(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> dict:
    """The latest Review's gate state for the UI.

    `state` is `no_review` / `blocked` / `needs_review` / `clear` (see
    app.services.review_gate.gate_status). `blocked` means a blocking quality
    finding (scope conflict / unsupported customer fact / hallucination /
    requirement conflict / hard security or compliance conflict) survived
    grounding verification, so PoC, delivery plan and documents are refused
    with 409 and the workflow reports `blocked` instead of `completed`.
    `decisions` carries the per-finding gate decision (single source of
    truth); `blockers` and `grounding_overrides` are derived from it.
    """
    from app.services import review_gate

    return review_gate.gate_status(db, project.id)


@router.get("/reviews/{review_id}", response_model=ReviewRead, summary="Get one review")
def get_review(
    review_id: str,
    _review_project: Project = Depends(get_review_project),
    db: Session = Depends(get_db),
) -> Review:
    return service.get_review(db, review_id)


@router.post(
    "/reviews/{review_id}/acknowledge",
    response_model=ReviewRead,
    summary="Human confirm a review (spec §9.2 Human Improve/Confirm)",
)
def acknowledge_review(
    review_id: str,
    _review_project: Project = Depends(_require_review_editor),
    db: Session = Depends(get_db),
) -> Review:
    return service.acknowledge_review(db, review_id)


@router.post(
    "/projects/{project_id}/reviews/{review_id}/clarify",
    response_model=ClarificationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Convert a finding into an open Clarification (spec §10 recommendation)",
)
def clarify_finding(
    review_id: str,
    payload: ClarifyFindingRequest,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> Clarification:
    return service.clarify_finding(db, project.id, review_id, payload)

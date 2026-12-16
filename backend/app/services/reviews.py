from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.clarification import Clarification
from app.models.review import FINDING_SEVERITIES, Review
from app.schemas.review import ClarifyFindingRequest
from app.services import review_engine
from app.services.ai_design_service import get_ai_design
from app.services.inputs import list_inputs
from app.services.clarifications import list_clarifications
from app.services.requirements import list_requirements
from app.services.risks import list_risks
from app.services.solution import get_blueprint, list_components
from app.services.context_revision import current_context_revision, touch_project_context


def list_reviews(db: Session, project_id: str) -> list[Review]:
    return list(
        db.scalars(
            select(Review)
            .where(Review.project_id == project_id)
            .order_by(Review.created_at.desc())
        ).all()
    )


def get_review(db: Session, review_id: str) -> Review:
    item = db.get(Review, review_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Review not found")
    return item


def create_review(db: Session, project_id: str) -> Review:
    """Run the independent Reviewer and persist a new review (spec §10)."""
    from app.models.project import Project

    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    requirements = list_requirements(db, project_id)
    clarifications = list_clarifications(db, project_id)
    risks = list_risks(db, project_id)
    blueprint = get_blueprint(db, project_id)
    ai_design = get_ai_design(db, project_id)
    components = list_components(db, project_id) if blueprint else []

    result = review_engine.review_solution(
        project, requirements, clarifications, risks, blueprint, ai_design,
        components, list_inputs(db, project_id),
    )
    review = Review(
        project_id=project_id,
        status="open",
        freshness_epoch=current_context_revision(db, project_id),
        **result,
    )
    db.add(review)
    db.commit()
    db.refresh(review)
    return review


def acknowledge_review(db: Session, review_id: str) -> Review:
    review = get_review(db, review_id)
    review.status = "acknowledged"
    db.commit()
    db.refresh(review)
    return review


def clarify_finding(
    db: Session, project_id: str, review_id: str, payload: ClarifyFindingRequest
) -> Clarification:
    """Turn a finding into an open Clarification (spec §10 recommendation pattern)."""
    review = get_review(db, review_id)
    if review.project_id != project_id:
        raise HTTPException(status_code=404, detail="Review not found")
    findings = review.findings or []
    if payload.finding_index >= len(findings):
        raise HTTPException(status_code=422, detail="finding_index out of range")
    finding = findings[payload.finding_index]
    if finding.get("severity") not in FINDING_SEVERITIES:
        raise HTTPException(status_code=422, detail="Invalid finding severity")

    priority = {"high": "critical", "medium": "high", "low": "medium"}[finding["severity"]]
    clar = Clarification(
        project_id=project_id,
        question=f"[Review] {finding['title']}：{finding['description']}",
        why=finding.get("recommendation", ""),
        priority=priority,
        status="open",
    )
    db.add(clar)
    touch_project_context(db, project_id, "clarification")
    db.commit()
    db.refresh(clar)
    return clar

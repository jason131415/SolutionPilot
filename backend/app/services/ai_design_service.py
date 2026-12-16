from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.ai_design import AIDesign
from app.schemas.ai_design import AIDesignUpdate
from app.services import ai_design as generator
from app.services.inputs import list_inputs
from app.services.requirements import require_requirements
from app.services.solution import get_blueprint
from app.services.context_revision import current_context_revision, touch_project_context


def get_ai_design(db: Session, project_id: str) -> AIDesign | None:
    return db.scalar(select(AIDesign).where(AIDesign.project_id == project_id))


def generate_ai_design(db: Session, project_id: str) -> AIDesign:
    """Generate (or regenerate) the AI design from project context (spec §8)."""
    from app.models.project import Project

    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    requirements = require_requirements(db, project_id, "AI 设计生成")
    inputs = list_inputs(db, project_id)
    blueprint = get_blueprint(db, project_id)

    data = generator.generate_ai_design(project, requirements, inputs, blueprint)
    design = get_ai_design(db, project_id)
    if design is None:
        design = AIDesign(
            project_id=project_id,
            freshness_epoch=current_context_revision(db, project_id),
            **data,
        )
        db.add(design)
    else:
        for key, value in data.items():
            setattr(design, key, value)
        # RC4-A: mark the regeneration time even when deterministic output is
        # unchanged, so freshness can be restored by recompute.
        design.updated_at = func.now()
        design.freshness_epoch = current_context_revision(db, project_id)
    db.commit()
    db.refresh(design)
    return design


def update_ai_design(
    db: Session, project_id: str, payload: AIDesignUpdate
) -> AIDesign:
    design = get_ai_design(db, project_id)
    if design is None:
        raise HTTPException(status_code=404, detail="AI design not found")
    data = payload.model_dump(exclude_unset=True)
    for key, value in data.items():
        setattr(design, key, value)
    touch_project_context(db, project_id, "ai_design")
    db.commit()
    db.refresh(design)
    return design

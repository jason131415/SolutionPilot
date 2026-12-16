from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.delivery import DELIVERY_STATUSES, DeliveryPlan
from app.schemas.delivery import DeliveryPlanUpdate
from app.services import delivery_planner as planner
from app.services import review_gate
from app.services.ai_design_service import get_ai_design
from app.services.clarifications import list_clarifications
from app.services.pocs import get_poc, list_test_cases
from app.services.reviews import list_reviews
from app.services.solution import get_blueprint, list_components
from app.services.context_revision import current_context_revision, touch_project_context


def get_delivery(db: Session, project_id: str) -> DeliveryPlan | None:
    return db.scalar(select(DeliveryPlan).where(DeliveryPlan.project_id == project_id))


def generate_delivery(db: Session, project_id: str) -> DeliveryPlan:
    from app.models.project import Project

    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    from app.services.requirements import require_requirements

    requirements = require_requirements(db, project_id, "交付计划生成")
    # P0-Q5: do not build a formal delivery plan on a context the reviewer has
    # already rejected (RC4-B1: PoC/Delivery were generated on top of an
    # out-of-scope AI design that Review had just flagged).
    review_gate.require_no_blocking_review(db, project_id, "交付计划生成")

    blueprint = get_blueprint(db, project_id)
    components = list_components(db, project_id) if blueprint else []
    poc = get_poc(db, project_id)
    reviews = list_reviews(db, project_id)
    review = reviews[0] if reviews else None
    ai_design = get_ai_design(db, project_id)
    test_cases = list_test_cases(db, project_id) if poc else []
    # Trusted authorization context: the anchored customer clause is what lets a
    # genuinely customer-backed integration survive; without it the read path can
    # only get stricter, never looser.
    from app.services.inputs import list_inputs

    try:
        data = planner.generate_delivery(
            project,
            requirements,
            components,
            poc,
            review,
            # P0-Q1/Q2: delivery work packages must respect the AI applicability
            # verdict — a project with no AI requirement gets no AI Engineer, no
            # RAG task, no Q&A metric.
            ai_applicable=bool(ai_design.applicable) if ai_design else False,
            blueprint=blueprint,
            clarifications=list_clarifications(db, project_id),
            test_case_count=len(test_cases),
            customer_inputs=list_inputs(db, project_id),
        )
    except planner.DeliveryGroundingError as exc:
        # P0-Q2 fail-closed: refuse rather than persist a plan that names facts
        # the project does not contain. Controlled 422 — never a 500.
        raise HTTPException(
            status_code=422,
            detail=(
                "交付计划生成已拒绝：生成结果引用了项目材料中不存在的事实（"
                + "；".join(exc.violations)
                + "）。这属于生成器缺陷，请保留现场并反馈。"
            ),
        ) from exc

    plan = get_delivery(db, project_id)
    if plan is None:
        plan = DeliveryPlan(
            project_id=project_id,
            status="proposed",
            freshness_epoch=current_context_revision(db, project_id),
        )
        db.add(plan)
        db.flush()
    for key, value in data.items():
        setattr(plan, key, value)
    # RC4-A: regeneration is a fresh evaluation at current inputs; advance
    # updated_at even when deterministic content happens to be unchanged.
    plan.updated_at = func.now()
    plan.freshness_epoch = current_context_revision(db, project_id)
    db.commit()
    db.refresh(plan)
    return plan


def update_delivery(db: Session, project_id: str, payload: DeliveryPlanUpdate) -> DeliveryPlan:
    plan = get_delivery(db, project_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="Delivery plan not found")
    data = payload.model_dump(exclude_unset=True)
    if "status" in data and data["status"] not in DELIVERY_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid delivery status")
    for key, value in data.items():
        setattr(plan, key, value)
    touch_project_context(db, project_id, "delivery")
    db.commit()
    db.refresh(plan)
    return plan

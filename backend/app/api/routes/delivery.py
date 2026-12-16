from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_accessible_project, require_project_editor
from app.core.database import get_db
from app.models.project import Project
from app.schemas.delivery import (
    CostEstimateRead,
    DeliveryBoardRead,
    DeliveryPlanRead,
    DeliveryPlanResponse,
    DeliveryPlanUpdate,
)
from app.services import cost_estimate, deliveries as service
from app.services.delivery_basis import delivery_basis_snapshot
from app.models.delivery import DeliveryPlan

router = APIRouter(prefix="/projects/{project_id}/delivery", tags=["delivery"])


def _plan_read(db: Session, plan: DeliveryPlan) -> DeliveryPlanRead:
    """DeliveryPlanRead plus the deterministic basis envelope.

    B2-05 (P1-05/06/07): the provenance (customer constraint / planning
    estimate / pending confirmation) is derived from live CustomerInput /
    Requirement / Clarification / Blueprint rows and attached at read time —
    no schema change, old rows stay compatible.
    """
    read = DeliveryPlanRead.model_validate(plan)
    basis = delivery_basis_snapshot(db, plan.project_id)
    read.schedule_basis = basis["schedule"]
    read.deployment_basis = basis["deployment"]
    read.migration_basis = basis["migration"]
    read.environment_basis = basis["environment"]
    return read


def _require_plan(db: Session, project_id: str):
    """Return the DeliveryPlan or 404 (cost estimate / board need a plan first)."""
    plan = service.get_delivery(db, project_id)
    if plan is None or not (plan.wbs or []):
        raise HTTPException(
            status_code=404,
            detail="尚无交付计划，请先生成交付计划后再查看成本估算与交付看板",
        )
    return plan


@router.get(
    "/cost-estimate",
    response_model=CostEstimateRead,
    summary="Cost estimate derived from delivery WBS (P2)",
)
def get_cost_estimate(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> CostEstimateRead:
    plan = _require_plan(db, project.id)
    return CostEstimateRead(**cost_estimate.compute_cost_estimate(plan.wbs))


@router.get(
    "/board",
    response_model=DeliveryBoardRead,
    summary="Delivery kanban board data (D2)",
)
def get_delivery_board(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> DeliveryBoardRead:
    plan = _require_plan(db, project.id)
    return DeliveryBoardRead(
        **cost_estimate.build_delivery_board(
            {"wbs": plan.wbs, "phases": plan.phases, "milestones": plan.milestones}
        )
    )


@router.get(
    "",
    response_model=DeliveryPlanResponse,
    summary="Get delivery plan (spec §11.2)",
)
def get_delivery(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> DeliveryPlanResponse:
    plan = service.get_delivery(db, project.id)
    return DeliveryPlanResponse(plan=_plan_read(db, plan) if plan else None)


@router.post(
    "/generate",
    response_model=DeliveryPlanRead,
    summary="Generate delivery plan (spec §11.2)",
)
def generate_delivery(
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> DeliveryPlanRead:
    return _plan_read(db, service.generate_delivery(db, project.id))


@router.put("", response_model=DeliveryPlanRead, summary="Update delivery plan")
def update_delivery(
    payload: DeliveryPlanUpdate,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> DeliveryPlanRead:
    return _plan_read(db, service.update_delivery(db, project.id, payload))

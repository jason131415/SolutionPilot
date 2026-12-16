"""Per-workflow-step data readiness counts (概览页摘要卡「数据视角」).

The workflow summary card used to show *run* progress (one WorkflowRun's
step results), which confused users whose data was produced panel-by-panel:
the card showed a half-finished run while the project's data was complete.
This endpoint reports what actually matters for the deliverable chain —
which steps already have data in the database.

Sprint 66: adds *_pending counts (rows awaiting human action — proposed
requirements, open clarifications/risks, unconfirmed components/poc/delivery).
The start-page next-actions card uses them as the real workload todo list;
the gated workflow run (whose Confirm & Next was a no-information gate) is
retired from the UI in favour of these content-level signals.
"""
from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_accessible_project
from app.core.database import get_db
from app.models.ai_design import AIDesign
from app.models.clarification import Clarification
from app.models.delivery import DeliveryPlan
from app.models.document import Document
from app.models.poc import PoC
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.review import Review
from app.models.risk import Risk
from app.models.solution_blueprint import SolutionBlueprint
from app.models.solution_component import SolutionComponent

router = APIRouter(prefix="/projects/{project_id}", tags=["summary"])


@router.get(
    "/data-readiness",
    summary="Data readiness counts per workflow step (requirement/clarification/risks/solution/ai_design/review/poc/delivery + documents)",
)
def data_readiness(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> dict:
    pid = project.id

    def count(model) -> int:
        return (
            db.scalar(
                select(func.count()).select_from(model).where(model.project_id == pid)
            )
            or 0
        )

    def count_pending(model, status: str) -> int:
        return (
            db.scalar(
                select(func.count())
                .select_from(model)
                .where(model.project_id == pid, model.status == status)
            )
            or 0
        )

    return {
        "project_id": pid,
        "requirements": count(Requirement),
        "clarifications": count(Clarification),
        "risks": count(Risk),
        "blueprint": count(SolutionBlueprint),
        "components": count(SolutionComponent),
        "ai_design": count(AIDesign),
        "reviews": count(Review),
        "poc": count(PoC),
        "delivery": count(DeliveryPlan),
        "documents": count(Document),
        # Sprint 66: 待人工处理的工作量（开始工作页待办清单的数据源）。
        "requirements_pending": count_pending(Requirement, "proposed"),
        "clarifications_pending": count_pending(Clarification, "open"),
        "risks_pending": count_pending(Risk, "open"),
        "components_pending": count_pending(SolutionComponent, "proposed"),
        "poc_pending": count_pending(PoC, "proposed"),
        "delivery_pending": count_pending(DeliveryPlan, "proposed"),
    }

"""Dashboard aggregation (Sprint 50, P0-6).

Moved out of routes/dashboard.py: the 7 grouped aggregations and the
per-project merge used to live in the route handler (§2 violation — the route
is now a thin Depends+call, mirroring services/admin.py as the §5.8 exemplar).
Aggregation stays in SQL (count/group_by, never whole-table fetches).
"""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.adr import ArchitectureDecision
from app.models.agent_run import AgentRun
from app.models.clarification import Clarification
from app.models.delivery import DeliveryPlan
from app.models.document import Document
from app.models.poc import PoC
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.review import Review
from app.models.risk import Risk
from app.models.solution_component import SolutionComponent
from app.models.user import User
from app.schemas.project import ProjectRead
from app.services.authz import visible_project_ids


def overview(db: Session, user: User) -> dict:
    visible_ids = visible_project_ids(db, user)
    projects = (
        list(
            db.scalars(
                select(Project)
                .where(Project.id.in_(visible_ids))
                .order_by(Project.updated_at.desc())
            ).all()
        )
        if visible_ids
        else []
    )

    confirmed_by_project = {
        pid: n
        for pid, n in db.execute(
            select(Requirement.project_id, func.count())
            .where(
                Requirement.status == "confirmed",
                Requirement.project_id.in_(visible_ids),
            )
            .group_by(Requirement.project_id)
        )
    }
    requirement_total_by_project = {
        pid: n
        for pid, n in db.execute(
            select(Requirement.project_id, func.count())
            .where(Requirement.project_id.in_(visible_ids))
            .group_by(Requirement.project_id)
        )
    }
    open_clar_by_project = {
        pid: n
        for pid, n in db.execute(
            select(Clarification.project_id, func.count())
            .where(
                Clarification.status == "open",
                Clarification.project_id.in_(visible_ids),
            )
            .group_by(Clarification.project_id)
        )
    }
    critical_risk_by_project = {
        pid: n
        for pid, n in db.execute(
            select(Risk.project_id, func.count())
            .where(
                Risk.severity == "critical",
                Risk.status == "open",
                Risk.project_id.in_(visible_ids),
            )
            .group_by(Risk.project_id)
        )
    }
    # latest review score per project (spec §4.1 Review Score)
    latest_review_stmt = (
        select(Review.project_id, Review.overall_score)
        .where(Review.project_id.in_(visible_ids))
        .distinct(Review.project_id)
        .order_by(Review.project_id, Review.created_at.desc())
    )
    latest_review_by_project = {pid: score for pid, score in db.execute(latest_review_stmt)}

    def _count_by_project(model) -> dict:
        return {
            pid: n
            for pid, n in db.execute(
                select(model.project_id, func.count())
                .where(model.project_id.in_(visible_ids))
                .group_by(model.project_id)
            )
        }

    agent_runs_by_project = _count_by_project(AgentRun)
    adrs_by_project = _count_by_project(ArchitectureDecision)
    documents_by_project = _count_by_project(Document)
    components_by_project = _count_by_project(SolutionComponent)
    poc_by_project = {
        pid
        for pid, in db.execute(
            select(PoC.project_id).where(PoC.project_id.in_(visible_ids)).distinct()
        )
    }
    delivery_by_project = {
        pid
        for pid, in db.execute(
            select(DeliveryPlan.project_id)
            .where(DeliveryPlan.project_id.in_(visible_ids))
            .distinct()
        )
    }

    rows = []
    for p in projects:
        rows.append(
            {
                **ProjectRead.model_validate(p).model_dump(),
                "confirmed_requirements": confirmed_by_project.get(p.id, 0),
                "total_requirements": requirement_total_by_project.get(p.id, 0),
                "open_clarifications": open_clar_by_project.get(p.id, 0),
                "critical_risks": critical_risk_by_project.get(p.id, 0),
                "latest_review_score": latest_review_by_project.get(p.id),
                "components": components_by_project.get(p.id, 0),
                "adrs": adrs_by_project.get(p.id, 0),
                "documents": documents_by_project.get(p.id, 0),
                "agent_runs": agent_runs_by_project.get(p.id, 0),
                "has_poc": p.id in poc_by_project,
                "has_delivery": p.id in delivery_by_project,
            }
        )

    review_scores = list(latest_review_by_project.values())
    avg_review = round(sum(review_scores) / len(review_scores)) if review_scores else None

    return {
        "stats": {
            "total_projects": len(projects),
            "active_projects": sum(1 for p in projects if p.status == "active"),
            "confirmed_requirements": sum(confirmed_by_project.values()),
            "total_requirements": sum(requirement_total_by_project.values()),
            "open_clarifications": sum(open_clar_by_project.values()),
            "critical_risks": sum(critical_risk_by_project.values()),
            "avg_review_score": avg_review,
            "total_adrs": sum(adrs_by_project.values()),
            "total_agent_runs": sum(agent_runs_by_project.values()),
            "total_documents": sum(documents_by_project.values()),
        },
        "projects": rows,
    }

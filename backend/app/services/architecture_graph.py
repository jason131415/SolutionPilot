"""Architecture visualisation data service (Sprint 18 feature C: 架构可视化).

Two read-only endpoints feed the frontend architecture panel:
  - get_architecture_graph: layered component graph (components grouped by
    type layer) + blueprint integrations + requirement links + stats.
  - get_review_trend: review score series over time (overall + three
    dimensions) for the score trend chart.
"""
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.project import Project
from app.models.requirement import Requirement
from app.models.review import Review
from app.models.solution_blueprint import SolutionBlueprint
from app.models.solution_component import SolutionComponent
from app.services.integration_scope import normalize_key_integrations

# layering order for the swim-lane layout (top → bottom)
LAYER_ORDER = [
    "external_system",
    "integration",
    "ai",
    "data",
    "backend",
    "frontend",
    "security",
    "infrastructure",
]

LAYER_LABELS = {
    "external_system": "外部系统",
    "integration": "集成",
    "ai": "AI",
    "data": "数据",
    "backend": "后端",
    "frontend": "前端",
    "security": "安全",
    "infrastructure": "基础设施",
}


def get_architecture_graph(db: Session, project_id: str) -> dict:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    components = list(
        db.scalars(
            select(SolutionComponent)
            .where(SolutionComponent.project_id == project_id)
            .order_by(SolutionComponent.created_at.asc())
        ).all()
    )
    blueprint = db.scalar(
        select(SolutionBlueprint).where(SolutionBlueprint.project_id == project_id)
    )
    requirements = list(
        db.scalars(
            select(Requirement)
            .where(Requirement.project_id == project_id)
            .order_by(Requirement.code.asc())
        ).all()
    )

    req_by_id = {r.id: r for r in requirements}

    layers = {
        layer: [
            {
                "id": c.id,
                "name": c.name,
                "type": c.type,
                "status": c.status,
                "technology": c.technology,
                "description": c.description,
                "responsibility": c.responsibility,
                "requirement_ids": list(c.related_requirement_ids or []),
            }
            for c in components
            if c.type == layer
        ]
        for layer in LAYER_ORDER
    }
    # components with an unknown type keep their own bucket at the end
    known = set(LAYER_ORDER)
    unknown = [c for c in components if c.type not in known]
    if unknown:
        layers["other"] = [
            {
                "id": c.id,
                "name": c.name,
                "type": c.type,
                "status": c.status,
                "technology": c.technology,
                "description": c.description,
                "responsibility": c.responsibility,
                "requirement_ids": list(c.related_requirement_ids or []),
            }
            for c in unknown
        ]

    # RC4-B1 C1 (§10): integrations are exposed with their scope and validated
    # requirement links. Deliberately NO `implements` edge is derived from an
    # integration — an `existing_context` system is background, and only a real
    # component→requirement link (the edges below) represents delivery
    # authorization. Keeping integrations out of the edge set is what makes it
    # impossible for a background entity to be drawn as implementing a
    # requirement; the fields are additive and the API stays backward compatible
    # (the frontend ignores unknown keys).
    valid_requirement_ids = {r.id for r in requirements}
    integrations = []
    if blueprint:
        for item in normalize_key_integrations(blueprint.key_integrations):
            if item["scope"] == "excluded":
                continue
            links = [
                rid
                for rid in item["related_requirement_ids"]
                if rid in valid_requirement_ids
            ]
            integrations.append(
                {
                    "name": item["name"],
                    "purpose": item.get("purpose") or "",
                    "scope": item["scope"],
                    "related_requirement_ids": links,
                }
            )

    # requirement links: component → requirement (implements)
    edges = []
    for c in components:
        for rid in c.related_requirement_ids or []:
            if rid in req_by_id:
                edges.append(
                    {
                        "component_id": c.id,
                        "requirement_id": rid,
                        "requirement_code": req_by_id[rid].code,
                        "type": "implements",
                    }
                )

    total_components = len(components)
    linked_components = len(
        {e["component_id"] for e in edges}
    )
    return {
        "project_id": project_id,
        "layers": list(layers.keys()),
        "layer_labels": {**LAYER_LABELS, "other": "其他"},
        "nodes": {
            layer: items for layer, items in layers.items() if items
        },
        "integrations": integrations,
        "requirements": [
            {
                "id": r.id,
                "code": r.code,
                "title": r.title,
                "priority": r.priority,
                "category": r.category,
                "status": r.status,
                "description": r.description,
            }
            for r in requirements
        ],
        "edges": edges,
        "stats": {
            "components": total_components,
            "linked_components": linked_components,
            "requirements": len(requirements),
            "integrations": len(integrations),
        },
    }


def get_review_trend(db: Session, project_id: str) -> dict:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    reviews = list(
        db.scalars(
            select(Review)
            .where(Review.project_id == project_id)
            .order_by(Review.created_at.asc())
        ).all()
    )
    series = []
    for r in reviews:
        scores = r.scores or {}
        series.append(
            {
                "id": r.id,
                "overall_score": r.overall_score,
                "requirement_coverage": scores.get("requirement_coverage"),
                "security": scores.get("security"),
                "delivery_feasibility": scores.get("delivery_feasibility"),
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
        )
    return {"project_id": project_id, "series": series, "count": len(series)}

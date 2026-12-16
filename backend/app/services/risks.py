from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.risk import RISK_SEVERITIES, RISK_STATUSES, Risk
from app.schemas.risk import RiskCreate, RiskUpdate
from app.services import extraction
from app.services import source_integrity
from app.services.inputs import list_inputs
from app.services.context_revision import (
    stamp_context_rows,
    touch_project_context,
)


def list_risks(db: Session, project_id: str) -> list[Risk]:
    order = {sev: i for i, sev in enumerate(RISK_SEVERITIES)}
    items = list(
        db.scalars(
            select(Risk).where(Risk.project_id == project_id).order_by(Risk.created_at.asc())
        ).all()
    )
    items.sort(key=lambda r: order.get(r.severity, 99))
    return items


def get_risk(db: Session, project_id: str, risk_id: str) -> Risk:
    item = db.get(Risk, risk_id)
    if item is None or item.project_id != project_id:
        raise HTTPException(status_code=404, detail="Risk not found")
    return item


def create_risk(db: Session, project_id: str, payload: RiskCreate) -> Risk:
    if payload.severity not in RISK_SEVERITIES:
        raise HTTPException(status_code=422, detail="Invalid severity")
    epoch = touch_project_context(db, project_id, "risk")
    item = Risk(
        project_id=project_id,
        title=payload.title,
        description=payload.description,
        category=payload.category,
        severity=payload.severity,
        status=payload.status,
        freshness_epoch=epoch,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def update_risk(
    db: Session, project_id: str, risk_id: str, payload: RiskUpdate
) -> Risk:
    item = get_risk(db, project_id, risk_id)
    data = payload.model_dump(exclude_unset=True)
    if "severity" in data and data["severity"] not in RISK_SEVERITIES:
        raise HTTPException(status_code=422, detail="Invalid severity")
    if "status" in data and data["status"] not in RISK_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid status")
    for key, value in data.items():
        setattr(item, key, value)
    item.freshness_epoch = touch_project_context(db, project_id, "risk")
    db.commit()
    db.refresh(item)
    return item


def delete_risk(db: Session, item: Risk) -> None:
    project_id = item.project_id
    db.delete(item)
    touch_project_context(db, project_id, "risk")
    db.commit()


def generate_risks(db: Session, project_id: str) -> list[Risk]:
    """Rule-based risk detection from customer inputs (spec Risk Register)."""
    inputs = list_inputs(db, project_id)
    existing = list_risks(db, project_id)
    existing_titles = {r.title for r in existing}

    created: list[Risk] = []
    for candidate in extraction.generate_risk_candidates(inputs):
        if candidate["title"] in existing_titles:
            continue
        item = Risk(
            project_id=project_id,
            title=candidate["title"],
            description=candidate["description"],
            category=candidate["category"],
            severity=candidate["severity"],
            status="open",
        )
        db.add(item)
        created.append(item)
        existing_titles.add(candidate["title"])
    # Rule-derived risks whose triggering material is gone — or whose claim the
    # material no longer supports — must stay needs-review rather than be
    # restamped fresh (see app.services.source_integrity).
    validated = source_integrity.validated_row_ids(db, project_id, "risk")
    stamp_context_rows(
        db,
        Risk,
        project_id,
        "risk",
        changed=bool(created),
        new_rows=created,
        validated_ids=validated,
    )
    db.commit()
    for item in created:
        db.refresh(item)
    return created

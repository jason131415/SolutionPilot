"""Change management service (Sprint 18 feature B: 需求变更管理).

A change request (CR) targets a requirement (or adds one), lists field-level
changes and captures an impact snapshot. Approval:
  1. applies the changes to the requirement (with enum validation),
  2. snapshots an immutable RequirementVersion for audit,
  3. marks the request approved — documents turn stale automatically via the
     source fingerprint (their input facts changed).
"""
from fastapi import HTTPException
from sqlalchemy import Integer, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.change_request import (
    CHANGEABLE_FIELDS,
    CHANGE_TYPES,
    ChangeRequest,
)
from app.models.requirement import (
    REQUIREMENT_CATEGORIES,
    REQUIREMENT_PRIORITIES,
    REQUIREMENT_STATUSES,
    Requirement,
)
from app.models.requirement_version import RequirementVersion
from app.schemas.change_management import ChangeCreate


def _next_cr_code(db: Session, project_id: str) -> str:
    # Numeric max (aligned with requirements._last_code_number, P3-2): string
    # max makes 'CR-999' > 'CR-1000', so the 4-digit boundary would
    # deterministically collide. The regex filter keeps non-standard codes
    # (manual fixes, imports) from breaking the cast.
    last = db.scalar(
        select(func.max(func.cast(func.split_part(ChangeRequest.code, "-", 2), Integer)))
        .where(
            ChangeRequest.project_id == project_id,
            ChangeRequest.code.op("~")(r"^CR-[0-9]+$"),
        )
    )
    return f"CR-{(last or 0) + 1:03d}"


def list_change_requests(db: Session, project_id: str) -> list[ChangeRequest]:
    return list(
        db.scalars(
            select(ChangeRequest)
            .where(ChangeRequest.project_id == project_id)
            .order_by(ChangeRequest.created_at.desc())
        ).all()
    )


def get_change_request(db: Session, project_id: str, cr_id: str) -> ChangeRequest:
    item = db.get(ChangeRequest, cr_id)
    if item is None or item.project_id != project_id:
        raise HTTPException(status_code=404, detail="Change request not found")
    return item


def _get_requirement(db: Session, project_id: str, requirement_id: str) -> Requirement:
    item = db.get(Requirement, requirement_id)
    if item is None or item.project_id != project_id:
        raise HTTPException(status_code=404, detail="Requirement not found")
    return item


def analyze_impact(
    db: Session, project_id: str, target_requirement_id: str | None
) -> dict:
    """Compute what approving the change would affect (read-only snapshot)."""
    components = []
    reviews_count = 0
    documents_count = 0
    if target_requirement_id:
        from app.models.solution_component import SolutionComponent

        components = [
            {
                "id": c.id,
                "name": c.name,
                "type": c.type,
                "status": c.status,
            }
            for c in db.scalars(
                select(SolutionComponent).where(
                    SolutionComponent.project_id == project_id,
                    SolutionComponent.related_requirement_ids.contains(
                        [target_requirement_id]
                    ),
                )
            ).all()
        ]
        from app.models.review import Review

        reviews_count = db.scalar(
            select(func.count(Review.id)).where(Review.project_id == project_id)
        ) or 0
        from app.models.document import Document

        documents_count = db.scalar(
            select(func.count(Document.id)).where(Document.project_id == project_id)
        ) or 0

    summary_parts = []
    if components:
        summary_parts.append(f"关联组件 {len(components)} 个")
    if reviews_count:
        summary_parts.append(f"已有评审 {reviews_count} 次需复核")
    if documents_count:
        summary_parts.append(f"已有文档 {documents_count} 份将标记为过期")
    summary = "，".join(summary_parts) or "暂无直接关联（仅需求本身变更）"

    return {
        "components": components,
        "reviews_count": reviews_count,
        "documents_count": documents_count,
        "summary": summary,
    }


def create_change_request(
    db: Session, project_id: str, payload: ChangeCreate
) -> ChangeRequest:
    if payload.change_type not in CHANGE_TYPES:
        raise HTTPException(status_code=422, detail="Invalid change type")

    target = None
    if payload.target_requirement_id:
        target = _get_requirement(db, project_id, payload.target_requirement_id)

    # record old values at creation time for a meaningful diff
    changes = []
    for item in payload.changes:
        field = item.field
        if field not in CHANGEABLE_FIELDS:
            raise HTTPException(
                status_code=422,
                detail=f"不可变更字段: {field}（可选: {', '.join(CHANGEABLE_FIELDS)}）",
            )
        old_value = None
        if target is not None:
            old_value = getattr(target, field, None)
        changes.append(
            {"field": field, "old_value": old_value, "new_value": item.new_value}
        )

    if not changes and not target:
        # requirement_add carries its payload in title/description/rationale
        pass

    impact = analyze_impact(db, project_id, payload.target_requirement_id)
    cr = ChangeRequest(
        project_id=project_id,
        code=_next_cr_code(db, project_id),
        title=payload.title,
        change_type=payload.change_type,
        description=payload.description,
        rationale=payload.rationale,
        requested_by=payload.requested_by,
        target_requirement_id=payload.target_requirement_id,
        changes=changes,
        impact=impact,
    )
    db.add(cr)
    try:
        db.commit()
    except IntegrityError:
        # Sprint 48 (P0-3): uq_change_requests_project_code backstop — a
        # concurrent create computed the same CR code. Explicit 409 (plan b,
        # aligned with 36C), never a bare 500.
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="序号并发冲突（CR 编号已被其他请求占用），请重试",
        ) from None
    db.refresh(cr)
    return cr


def _apply_changes(db: Session, target: Requirement, changes: list) -> None:
    for ch in changes:
        field = ch["field"]
        new_value = ch.get("new_value")
        if field == "priority" and new_value not in REQUIREMENT_PRIORITIES:
            raise HTTPException(status_code=422, detail=f"无效 priority: {new_value}")
        if field == "category" and new_value not in REQUIREMENT_CATEGORIES:
            raise HTTPException(status_code=422, detail=f"无效 category: {new_value}")
        if field == "status" and new_value not in REQUIREMENT_STATUSES:
            raise HTTPException(status_code=422, detail=f"无效 status: {new_value}")
        setattr(target, field, new_value)


def _next_version_number(db: Session, requirement_id: str) -> int:
    """Next snapshot version for a requirement (read-then-write; the
    uq_requirement_versions_req_version constraint is the backstop, Sprint 48)."""
    last = db.scalar(
        select(func.max(RequirementVersion.version)).where(
            RequirementVersion.requirement_id == requirement_id
        )
    )
    return (last or 0) + 1


def _snapshot_version(
    db: Session,
    project_id: str,
    requirement: Requirement,
    change_request_id: str | None,
) -> RequirementVersion:
    version = _next_version_number(db, requirement.id)
    snap = RequirementVersion(
        project_id=project_id,
        requirement_id=requirement.id,
        version=version,
        change_request_id=change_request_id,
        code=requirement.code,
        title=requirement.title,
        category=requirement.category,
        priority=requirement.priority,
        description=requirement.description,
        status=requirement.status,
        assumption=requirement.assumption,
    )
    db.add(snap)
    return snap


def approve_change(db: Session, project_id: str, cr_id: str) -> ChangeRequest:
    item = get_change_request(db, project_id, cr_id)
    if item.status != "proposed":
        raise HTTPException(
            status_code=409, detail=f"仅 proposed 状态可批准（当前 {item.status}）"
        )

    if item.target_requirement_id:
        target = _get_requirement(db, project_id, item.target_requirement_id)
        _apply_changes(db, target, item.changes or [])
        _snapshot_version(db, project_id, target, item.id)

    item.status = "approved"
    try:
        db.commit()
    except IntegrityError:
        # Sprint 48 (P0-3): uq_requirement_versions_req_version backstop — two
        # CRs against the same requirement approved concurrently both computed
        # version = max()+1. The whole approval rolls back (requirement edit
        # included); the loser retries and re-reads the new max.
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="版本快照并发冲突（同一需求的另一变更正在批准），请重试",
        ) from None
    db.refresh(item)
    return item


def reject_change(db: Session, project_id: str, cr_id: str) -> ChangeRequest:
    item = get_change_request(db, project_id, cr_id)
    if item.status != "proposed":
        raise HTTPException(
            status_code=409, detail=f"仅 proposed 状态可拒绝（当前 {item.status}）"
        )
    item.status = "rejected"
    db.commit()
    db.refresh(item)
    return item


def delete_change_request(db: Session, item: ChangeRequest) -> None:
    db.delete(item)
    db.commit()


def list_requirement_versions(
    db: Session, project_id: str, requirement_id: str
) -> list[RequirementVersion]:
    _get_requirement(db, project_id, requirement_id)
    return list(
        db.scalars(
            select(RequirementVersion)
            .where(
                RequirementVersion.project_id == project_id,
                RequirementVersion.requirement_id == requirement_id,
            )
            .order_by(RequirementVersion.version.desc())
        ).all()
    )


def list_recent_versions(db: Session, project_id: str, limit: int = 20) -> list[RequirementVersion]:
    return list(
        db.scalars(
            select(RequirementVersion)
            .where(RequirementVersion.project_id == project_id)
            .order_by(RequirementVersion.created_at.desc())
            .limit(limit)
        ).all()
    )

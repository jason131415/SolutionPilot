from fastapi import HTTPException
from sqlalchemy import Integer, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.adr import ADR_STATUSES, ArchitectureDecision
from app.schemas.adr import ADRUpdate
from app.services import adr_generator as generator
from app.services.ai_design_service import get_ai_design
from app.services.solution import get_blueprint, list_components


def list_adrs(db: Session, project_id: str) -> list[ArchitectureDecision]:
    return list(
        db.scalars(
            select(ArchitectureDecision)
            .where(ArchitectureDecision.project_id == project_id)
            .order_by(ArchitectureDecision.code.asc())
        ).all()
    )


def get_adr(db: Session, project_id: str, adr_id: str) -> ArchitectureDecision:
    item = db.get(ArchitectureDecision, adr_id)
    if item is None or item.project_id != project_id:
        raise HTTPException(status_code=404, detail="ADR not found")
    return item


def _last_code_number(db: Session, project_id: str) -> int:
    """Highest ADR number already persisted for the project (0 when none)."""
    # P3-2 (WorkBuddy): numeric max — string max makes 'ADR-999' > 'ADR-1000'.
    last = db.scalar(
        select(
            func.max(func.cast(func.split_part(ArchitectureDecision.code, "-", 2), Integer))
        )
        .where(
            ArchitectureDecision.project_id == project_id,
            # P3-7 guard: only well-formed codes take part in the max — a
            # non-numeric suffix would make cast() raise (DataError -> 500).
            ArchitectureDecision.code.op("~")(r"^[A-Z]+-[0-9]+$"),
        )
    )
    return last or 0


def _next_code(db: Session, project_id: str) -> str:
    """Next ADR code for a SINGLE insert that is committed before the next call.

    Do NOT call this in a loop: `func.max()` cannot see rows added to the same
    unflushed session, so every iteration would return the same code. Batch
    callers must pre-compute a starting number and increment it locally — see
    `generate_adrs` below.
    """
    return f"ADR-{_last_code_number(db, project_id) + 1:03d}"


def generate_adrs(db: Session, project_id: str) -> list[ArchitectureDecision]:
    from app.models.project import Project

    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    ai_design = get_ai_design(db, project_id)
    blueprint = get_blueprint(db, project_id)
    components = list_components(db, project_id) if blueprint else []
    if ai_design is None:
        raise HTTPException(status_code=422, detail="AI Design not generated yet")

    drafts = generator.generate_adrs(ai_design, components, blueprint)
    existing_titles = {a.title for a in list_adrs(db, project_id)}
    created: list[ArchitectureDecision] = []
    # Sprint 30 阶段 1.4: pre-compute the starting number once and increment it
    # locally. This used to call `_next_code(db, project_id)` per draft, but
    # `func.max()` cannot see the rows already added to this unflushed session —
    # so every ADR in a batch got the SAME code. Live data carried the damage:
    # one project held 7 rows all numbered ADR-001, each with a different title.
    # Same shape (and same fix) as requirement_agent._persist_llm.
    next_number = _last_code_number(db, project_id) + 1
    for draft in drafts:
        if draft["title"] in existing_titles:
            continue
        adr = ArchitectureDecision(
            project_id=project_id,
            code=f"ADR-{next_number:03d}",
            status="proposed",
            **{k: v for k, v in draft.items() if k != "keywords"},
        )
        next_number += 1
        db.add(adr)
        created.append(adr)
        existing_titles.add(draft["title"])
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="ADR 编号并发冲突（ADR 编号已被其他请求占用），请重试",
        ) from None
    for adr in created:
        db.refresh(adr)
    return created


def update_adr(
    db: Session, project_id: str, adr_id: str, payload: ADRUpdate
) -> ArchitectureDecision:
    item = get_adr(db, project_id, adr_id)
    data = payload.model_dump(exclude_unset=True)
    if "status" in data and data["status"] not in ADR_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid ADR status")
    for key, value in data.items():
        setattr(item, key, value)
    db.commit()
    db.refresh(item)
    return item


def delete_adr(db: Session, project_id: str, adr_id: str) -> None:
    item = get_adr(db, project_id, adr_id)
    db.delete(item)
    db.commit()

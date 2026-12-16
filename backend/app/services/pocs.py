from fastapi import HTTPException
from sqlalchemy import Integer, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.poc import TEST_CASE_STATUSES, PoC, PoCTestCase
from app.models.requirement import Requirement
from app.schemas.poc import PoCUpdate, TestCaseCreate, TestCaseUpdate
from app.services import poc_generator as generator
from app.services import review_gate
from app.services.ai_design_service import get_ai_design
from app.services.requirements import require_requirements
from app.services.solution import get_blueprint, list_components
from app.services.context_revision import current_context_revision, touch_project_context


def get_poc(db: Session, project_id: str) -> PoC | None:
    return db.scalar(select(PoC).where(PoC.project_id == project_id))


def list_test_cases(db: Session, project_id: str) -> list[PoCTestCase]:
    return list(
        db.scalars(
            select(PoCTestCase)
            .where(PoCTestCase.project_id == project_id)
            .order_by(PoCTestCase.created_at.asc())
        ).all()
    )


def _next_tc_number(db: Session, poc_id: str) -> int:
    # Numeric max (aligned with requirements._last_code_number, P3-2): string
    # max makes 'TC-999' > 'TC-1000' and the boundary would collide forever.
    max_num = db.scalar(
        select(func.max(func.cast(func.split_part(PoCTestCase.code, "-", 2), Integer)))
        .where(
            PoCTestCase.poc_id == poc_id,
            PoCTestCase.code.op("~")(r"^TC-[0-9]+$"),
        )
    )
    return (max_num or 0) + 1


def generate_poc(db: Session, project_id: str) -> dict:
    from app.models.project import Project

    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    requirements = require_requirements(db, project_id, "PoC 设计生成")
    # P0-Q5: a Review that found a blocking quality issue stops automatic
    # downstream generation (controlled 409 — never a silent skip, never a 500).
    review_gate.require_no_blocking_review(db, project_id, "PoC 设计生成")
    blueprint = get_blueprint(db, project_id)
    components = list_components(db, project_id) if blueprint else []
    ai_design = get_ai_design(db, project_id)
    # Trusted authorization context (see deliveries.generate_delivery): the
    # anchored customer clause enables genuine indirect authorizations; without
    # it the read path only ever gets stricter.
    from app.services.inputs import list_inputs
    from app.services.clarifications import list_clarifications

    data = generator.generate_poc(
        project, requirements, blueprint, components, ai_design, [],
        # P0-Q1/Q2: an N/A AI design must not leak AI terms into the PoC
        # out-of-scope list ("Agent 多步自动化", "模型微调") for a project that
        # never asked for AI.
        ai_applicable=bool(ai_design.applicable) if ai_design else False,
        customer_inputs=list_inputs(db, project_id),
        clarifications=list_clarifications(db, project_id),
    )
    poc = get_poc(db, project_id)
    if poc is None:
        poc = PoC(
            project_id=project_id,
            status="proposed",
            freshness_epoch=current_context_revision(db, project_id),
        )
        db.add(poc)
        db.flush()
    for key, value in data.items():
        if key not in ("test_cases", "coverage_summary"):
            setattr(poc, key, value)
    # RC4-A: regeneration is a fresh evaluation at current inputs; advance
    # updated_at even when deterministic content happens to be unchanged.
    poc.updated_at = func.now()
    poc.freshness_epoch = current_context_revision(db, project_id)

    # Only generated rows participate in generated-case deduplication. A manual
    # case with the same scenario cannot suppress a distinct customer metric.
    existing = {tc.generated_key: tc for tc in list_test_cases(db, project_id)
                if tc.generated_key}
    created = []
    number = _next_tc_number(db, poc.id)
    for case in data["test_cases"]:
        if case["generated_key"] in existing:
            matched = existing[case["generated_key"]]
            # Append-only regeneration still records a newly linked requirement
            # when its validation dimension and target already exist.
            matched.related_requirement_ids = list(dict.fromkeys(
                [*(matched.related_requirement_ids or []), *case["related_requirement_ids"]]
            ))
            continue
        item = PoCTestCase(
            poc_id=poc.id,
            project_id=project_id,
            code=f"TC-{number:03d}",
            status="pending",
            **case,
        )
        number += 1
        db.add(item)
        created.append(item)
        existing[case["generated_key"]] = item
    try:
        db.commit()
    except IntegrityError:
        # Sprint 48 (P0-3): uq_poc_test_cases_poc_code backstop — two generate
        # calls raced and computed the same TC numbers. Whole generation rolls
        # back; the caller retries against the new max.
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="序号并发冲突（TC 编号已被并发生成占用），请重试",
        ) from None
    db.refresh(poc)
    for item in created:
        db.refresh(item)
    return {"poc": poc, "test_cases": list_test_cases(db, project_id)}


def update_poc(db: Session, project_id: str, payload: PoCUpdate) -> PoC:
    poc = get_poc(db, project_id)
    if poc is None:
        raise HTTPException(status_code=404, detail="PoC not found")
    data = payload.model_dump(exclude_unset=True)
    for key, value in data.items():
        setattr(poc, key, value)
    touch_project_context(db, project_id, "poc")
    db.commit()
    db.refresh(poc)
    return poc


# ---- test cases ------------------------------------------------------------


def get_test_case(db: Session, tc_id: str) -> PoCTestCase:
    item = db.get(PoCTestCase, tc_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Test case not found")
    return item


def _validate_related_requirements(db: Session, project_id: str, ids: list[str]) -> None:
    if not ids:
        return
    existing = set(db.scalars(
        select(Requirement.id).where(
            Requirement.project_id == project_id, Requirement.id.in_(ids)
        )
    ).all())
    if len(existing) != len(set(ids)):
        raise HTTPException(status_code=422, detail="Related requirements must exist in this project")


def create_test_case(
    db: Session, project_id: str, payload: TestCaseCreate
) -> PoCTestCase:
    poc = get_poc(db, project_id)
    if poc is None:
        raise HTTPException(status_code=404, detail="PoC not found; generate PoC first")
    _validate_related_requirements(db, project_id, payload.related_requirement_ids)
    item = PoCTestCase(
        poc_id=poc.id,
        project_id=project_id,
        code=f"TC-{_next_tc_number(db, poc.id):03d}",
        status="pending",
        **payload.model_dump(),
    )
    db.add(item)
    touch_project_context(db, project_id, "poc")
    try:
        db.commit()
    except IntegrityError:
        # Sprint 48 (P0-3): same backstop as generate_poc (plan b, 36C).
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="序号并发冲突（TC 编号已被其他请求占用），请重试",
        ) from None
    db.refresh(item)
    return item


def update_test_case(
    db: Session, project_id: str, tc_id: str, payload: TestCaseUpdate
) -> PoCTestCase:
    item = get_test_case(db, tc_id)
    if item.project_id != project_id:
        raise HTTPException(status_code=404, detail="Test case not found")
    data = payload.model_dump(exclude_unset=True)
    if "status" in data and data["status"] not in TEST_CASE_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid test case status")
    if "related_requirement_ids" in data:
        if data["related_requirement_ids"] is None:
            raise HTTPException(status_code=422, detail="Related requirements must be a list")
        _validate_related_requirements(db, project_id, data["related_requirement_ids"])
    if item.generated_key and any(
        key in data and data[key] != getattr(item, key)
        for key in ("scenario", "metric", "target")
    ):
        item.generated_key = None
        item.target_basis = "manual_override"
    for key, value in data.items():
        setattr(item, key, value)
    touch_project_context(db, project_id, "poc")
    db.commit()
    db.refresh(item)
    return item


def delete_test_case(db: Session, project_id: str, tc_id: str) -> None:
    item = get_test_case(db, tc_id)
    if item.project_id != project_id:
        raise HTTPException(status_code=404, detail="Test case not found")
    db.delete(item)
    touch_project_context(db, project_id, "poc")
    db.commit()

import re
from difflib import SequenceMatcher

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.solution_blueprint import SolutionBlueprint
from app.models.solution_component import COMPONENT_TYPES, SolutionComponent
from app.schemas.solution import ComponentCreate, ComponentUpdate, SolutionBlueprintUpdate
from app.services import solution_generator as generator
from app.services.clarifications import list_clarifications
from app.services.inputs import list_inputs
from app.services.requirements import list_requirements
from app.services.risks import list_risks
from app.services.context_revision import current_context_revision, touch_project_context
from app.services.integration_scope import reconcile_open_decisions, sanitize_key_integrations


def _norm_name(name: str) -> str:
    """Normalize a component name for duplicate comparison: lowercase,
    strip separators/parentheses, keep CJK letters and alphanumerics."""
    s = name.lower().strip()
    return re.sub(r"[\s_\-/()（）\[\]【】:：.．,，+]+", "", s)


def component_name_duplicate(
    new_name: str, existing_names: list[str], threshold: float = 0.86
) -> bool:
    """Decide whether a proposed component name duplicates an existing one,
    tolerating LLM naming drift (case / separators / suffix variation).

    Exact normalized match, mutual containment (short side >= 4 chars), or a
    fuzzy character ratio above `threshold` all count as duplicates.
    """
    n = _norm_name(new_name)
    if not n:
        return False
    for ex in existing_names:
        e = _norm_name(ex)
        if not e:
            continue
        if n == e:
            return True
        if len(n) >= 4 and (n in e or e in n):
            return True
        if SequenceMatcher(None, n, e).ratio() >= threshold:
            return True
    return False


def get_blueprint(db: Session, project_id: str) -> SolutionBlueprint | None:
    return db.scalar(
        select(SolutionBlueprint).where(SolutionBlueprint.project_id == project_id)
    )


def create_blueprint(db: Session, project_id: str, data: dict) -> SolutionBlueprint:
    bp = SolutionBlueprint(
        project_id=project_id,
        freshness_epoch=current_context_revision(db, project_id),
        **data,
    )
    db.add(bp)
    db.commit()
    db.refresh(bp)
    return bp


def update_blueprint(
    db: Session, project_id: str, payload: SolutionBlueprintUpdate
) -> SolutionBlueprint:
    bp = get_blueprint(db, project_id)
    if bp is None:
        raise HTTPException(status_code=404, detail="Solution blueprint not found")
    data = payload.model_dump(exclude_unset=True)
    from app.services.solution_semantics import MARKER, append_dispositions, read_dispositions
    from app.services.requirement_sources import source_anchor_valid
    dispositions = data.pop("requirement_dispositions", None)
    reqs = list_requirements(db, project_id)
    if dispositions is not None:
        # Ordinary body edits forward the existing hidden audit records.
        # Keeping a bad/stale record unchanged is not approving it: the shared
        # gate still rejects it. Changed records require explicit validation.
        if dispositions != read_dispositions(bp.solution_overview):
            by_id = {identity: r for r in reqs for identity in (r.id, r.code)}
            resolved = [by_id.get(record["requirement_id"]) for record in dispositions]
            ids = [req.id for req in resolved if req is not None]
            if len(set(ids)) != len(ids):
                raise HTTPException(422, "同一需求不能有相互矛盾的多条承接记录")
            for record, req in zip(dispositions, resolved):
                if req is None:
                    raise HTTPException(422, "承接必须关联本项目需求")
                if record.get("source_ref") is not None:
                    valid = source_anchor_valid(record, req)
                else:
                    # Retain the existing manual quotation guard unchanged.
                    valid = bool(req.source_quote and record.get("source_quote") in req.source_quote)
                if not valid:
                    raise HTTPException(422, "承接必须关联当前来源标识或真实原文摘录")
        overview = data.get("solution_overview", bp.solution_overview)
        data["solution_overview"] = (overview or "").split(MARKER)[0].rstrip()
        if dispositions:
            data["solution_overview"] = append_dispositions(data["solution_overview"], dispositions)
    # A01: any manual (human) edit marks the blueprint as human-edited so that
    # regeneration never silently overwrites reviewed content (spec §22.3).
    if data:
        data["human_edited"] = True
    from app.services.solution_history import save
    save(db, project_id, "蓝图修改前")
    for key, value in data.items():
        setattr(bp, key, value)
    touch_project_context(db, project_id, "blueprint")
    db.commit()
    db.refresh(bp)
    return bp


def generate_solution(db: Session, project_id: str, rebuild: bool = False) -> dict:
    """Generate (or regenerate) the Blueprint and proposed components (spec §7).

    rebuild=False (default): incremental merge — keep existing components,
    add missing ones (dedupe by name, incl. synonyms).
    rebuild=True: 全量重建 — delete all existing components first, then
    insert exactly what this run generates.
    """
    from app.models.project import Project

    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    requirements = list_requirements(db, project_id)
    risks = list_risks(db, project_id)
    clarifications = list_clarifications(db, project_id)
    inputs = list_inputs(db, project_id)

    data = generator.generate_blueprint(project, requirements, risks, clarifications, inputs)
    data["key_integrations"], _ = sanitize_key_integrations(
        data.get("key_integrations", []), requirements, customer_inputs=inputs
    )
    data["open_decisions"] = reconcile_open_decisions(
        data.get("open_decisions", []), data["key_integrations"], clarifications
    )
    bp = get_blueprint(db, project_id)
    if bp is None:
        bp = create_blueprint(db, project_id, data)
    elif not bp.human_edited:
        # A01: preserve human-edited blueprint across regeneration.
        for key, value in data.items():
            setattr(bp, key, value)
        # RC4-A: regeneration is a fresh evaluation against current inputs;
        # advance updated_at even when deterministic output happens to be
        # identical (SQLAlchemy would otherwise skip the UPDATE entirely and
        # downstream freshness could never be restored).
        bp.updated_at = func.now()
        bp.freshness_epoch = current_context_revision(db, project_id)
        db.commit()
        db.refresh(bp)

    # 全量重建：先清掉所有旧组件（含人工编辑），existing_names 随之为空、去重自然失效
    if rebuild:
        for old in list_components(db, project_id):
            db.delete(old)
        db.commit()

    # components: keep existing, add missing (dedupe by name incl. synonyms)
    existing_names = [c.name for c in list_components(db, project_id)]
    created = []
    for c in generator.generate_components(project, requirements):
        if component_name_duplicate(c["name"], existing_names):
            continue
        item = SolutionComponent(project_id=project_id, status="proposed", **c)
        db.add(item)
        created.append(item)
        existing_names.append(c["name"])
    db.commit()
    for item in created:
        db.refresh(item)

    return {
        "blueprint": bp,
        "components": list_components(db, project_id),
        "created_components": created,
    }


# ---- components ------------------------------------------------------------


def list_components(db: Session, project_id: str) -> list[SolutionComponent]:
    return list(
        db.scalars(
            select(SolutionComponent)
            .where(SolutionComponent.project_id == project_id)
            .order_by(SolutionComponent.created_at.asc())
        ).all()
    )


def get_component(db: Session, project_id: str, component_id: str) -> SolutionComponent:
    item = db.get(SolutionComponent, component_id)
    if item is None or item.project_id != project_id:
        raise HTTPException(status_code=404, detail="Component not found")
    return item


def _validate_requirement_links(
    db: Session, project_id: str, related_requirement_ids: list[str]
) -> None:
    """A03: every linked requirement must exist and belong to this project."""
    if not related_requirement_ids:
        return
    from app.models.requirement import Requirement

    found = set(
        db.scalars(
            select(Requirement.id).where(
                Requirement.id.in_(related_requirement_ids),
                Requirement.project_id == project_id,
            )
        ).all()
    )
    missing = [rid for rid in related_requirement_ids if rid not in found]
    if missing:
        raise HTTPException(
            status_code=422,
            detail=f"related_requirement_ids 不存在或不属于当前项目: {missing}",
        )


def create_component(
    db: Session, project_id: str, payload: ComponentCreate
) -> SolutionComponent:
    if payload.type not in COMPONENT_TYPES:
        raise HTTPException(status_code=422, detail="Invalid component type")
    _validate_requirement_links(db, project_id, payload.related_requirement_ids)
    from app.services.solution_history import save
    save(db, project_id, "组件新增前")
    item = SolutionComponent(project_id=project_id, status="proposed", **payload.model_dump())
    db.add(item)
    touch_project_context(db, project_id, "component")
    db.commit()
    db.refresh(item)
    return item


def update_component(
    db: Session, project_id: str, component_id: str, payload: ComponentUpdate
) -> SolutionComponent:
    item = get_component(db, project_id, component_id)
    data = payload.model_dump(exclude_unset=True)
    if "type" in data and data["type"] not in COMPONENT_TYPES:
        raise HTTPException(status_code=422, detail="Invalid component type")
    if "related_requirement_ids" in data:
        _validate_requirement_links(db, project_id, data["related_requirement_ids"])
    from app.services.solution_history import save
    save(db, project_id, "组件修改前")
    for key, value in data.items():
        setattr(item, key, value)
    touch_project_context(db, project_id, "component")
    db.commit()
    db.refresh(item)
    return item


def delete_component(db: Session, item: SolutionComponent) -> None:
    project_id = item.project_id
    from app.services.solution_history import save
    save(db, project_id, "组件删除前")
    db.delete(item)
    touch_project_context(db, project_id, "component")
    db.commit()

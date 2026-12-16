"""Project template service — capture finished-project knowledge as a reusable
template, and instantiate a new project from it (Sprint 18 feature A: 经验复用).

The template snapshot is a plain, decoupled copy: requirements (as field
values), the solution blueprint's ten sections, components (with requirement
links stored as titles) and the AI design. Instantiating re-numbers
requirements RQ-001.., creates a fresh blueprint / components / AI design and
re-maps component requirement links by exact title match.
"""
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.services.authz import can_access_project
from app.models.ai_design import AIDesign
from app.models.organization_member import OrganizationMember
from app.models.project import Project
from app.models.project_template import ProjectTemplate
from app.models.requirement import Requirement
from app.models.solution_blueprint import SolutionBlueprint
from app.models.solution_component import SolutionComponent
from app.models.user import User
from app.schemas.project import ProjectCreate
from app.schemas.project_template import (
    TemplateDiffBlueprint,
    TemplateDiffRead,
    TemplateDiffSection,
    TemplateInstantiate,
)

BLUEPRINT_FIELDS = [
    "business_goal",
    "design_principles",
    "solution_overview",
    "key_integrations",
    "security_approach",
    "deployment_approach",
    "ai_approach",
    "key_assumptions",
    "open_decisions",
]

AI_DESIGN_FIELDS = [
    "capabilities",
    "model_strategy",
    "rag_strategy",
    "agent_strategy",
    "tool_strategy",
    "evaluation_strategy",
    "safety_strategy",
    "rationale",
]


def _normalize(value: str) -> str:
    import re

    return re.sub(r"\s+", "", value)


def _group_key(name: str) -> str:
    """Version-family key: whitespace-stripped, case-folded template name."""
    return _normalize(name.strip().lower()) or name.strip()


def list_templates(db: Session) -> list[ProjectTemplate]:
    """Return only the latest version of each template family."""
    max_v = (
        select(
            ProjectTemplate.group_key,
            func.max(ProjectTemplate.version).label("maxv"),
        )
        .group_by(ProjectTemplate.group_key)
        .subquery()
    )
    return list(
        db.scalars(
            select(ProjectTemplate)
            .join(
                max_v,
                (ProjectTemplate.group_key == max_v.c.group_key)
                & (ProjectTemplate.version == max_v.c.maxv),
            )
            .order_by(ProjectTemplate.updated_at.desc())
        ).all()
    )


def get_template(db: Session, template_id: str) -> ProjectTemplate:
    tpl = db.get(ProjectTemplate, template_id)
    if tpl is None:
        raise HTTPException(status_code=404, detail="Template not found")
    return tpl


def list_template_versions(db: Session, template_id: str) -> list[ProjectTemplate]:
    """Return every version of the same template family (newest first)."""
    tpl = get_template(db, template_id)
    return list(
        db.scalars(
            select(ProjectTemplate)
            .where(ProjectTemplate.group_key == tpl.group_key)
            .order_by(ProjectTemplate.version.desc())
        ).all()
    )


def _snapshot_from_project(
    db: Session, project_id: str
) -> dict:
    requirements = list(
        db.scalars(
            select(Requirement)
            .where(Requirement.project_id == project_id)
            .order_by(Requirement.created_at.asc())
        ).all()
    )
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
    ai_design = db.scalar(
        select(AIDesign).where(AIDesign.project_id == project_id)
    )

    if not requirements and not components and blueprint is None:
        raise HTTPException(
            status_code=422,
            detail="项目内容不足：请先生成需求或方案后再沉淀为模板",
        )

    # component → requirement titles (exact, from current related ids)
    title_by_id = {r.id: r.title for r in requirements}
    components_snap = []
    for c in components:
        titles = [
            title_by_id[rid]
            for rid in (c.related_requirement_ids or [])
            if rid in title_by_id
        ]
        components_snap.append(
            {
                "name": c.name,
                "type": c.type,
                "description": c.description,
                "responsibility": c.responsibility,
                "technology": c.technology,
                "capabilities": list(c.capabilities or []),
                "purpose": c.purpose,
                "requirement_titles": titles,
            }
        )

    blueprint_snap = None
    if blueprint is not None:
        blueprint_snap = {
            field: getattr(blueprint, field) for field in BLUEPRINT_FIELDS
        }

    ai_design_snap = None
    if ai_design is not None:
        ai_design_snap = {
            field: getattr(ai_design, field) for field in AI_DESIGN_FIELDS
        }

    return {
        "requirements": [
            {
                "title": r.title,
                "category": r.category,
                "priority": r.priority,
                "description": r.description,
                "assumption": r.assumption,
            }
            for r in requirements
        ],
        "blueprint": blueprint_snap,
        "components": components_snap,
        "ai_design": ai_design_snap,
    }


def create_template(
    db: Session,
    project_id: str,
    name: str,
    description: str | None,
    industry: str | None,
    user: User,
) -> ProjectTemplate:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    snapshot = _snapshot_from_project(db, project_id)
    gk = _group_key(name)

    # Retry on (group_key, version) unique collision (concurrent same-name
    # snapshots both compute the same version + 1). Up to 5 attempts gives
    # concurrent creators stable, contiguous versions; if all attempts
    # collide we still raise 409 instead of leaking an IntegrityError 500.
    last_err: Exception | None = None
    for _ in range(5):
        last = db.scalar(
            select(func.max(ProjectTemplate.version)).where(
                ProjectTemplate.group_key == gk
            )
        )
        version = (last or 0) + 1
        tpl = ProjectTemplate(
            name=name,
            group_key=gk,
            version=version,
            description=description,
            industry=industry,
            source_project_id=project_id,
            owner_id=user.id,
            org_id=_primary_org_id(db, user),
            snapshot=snapshot,
        )
        db.add(tpl)
        try:
            db.commit()
        except IntegrityError as e:
            db.rollback()
            last_err = e
            continue
        db.refresh(tpl)
        return tpl
    raise HTTPException(
        status_code=409,
        detail=f"同族模板版本并发写入冲突（{gk}），请重试",
    ) from last_err


def delete_template(db: Session, tpl: ProjectTemplate) -> None:
    db.delete(tpl)
    db.commit()


def can_access_template(db: Session, user: User, tpl: ProjectTemplate) -> bool:
    """Template visibility (workbuddy P1-1): superuser, the template creator,
    or anyone who can access the source project. Everything else -> False so
    routes return 404 without leaking template existence."""
    if user.is_superuser:
        return True
    if tpl.owner_id == user.id:
        return True
    if tpl.source_project_id:
        project = db.get(Project, tpl.source_project_id)
        if project is not None and can_access_project(db, user, project):
            return True
    return False


def visible_templates(db: Session, user: User) -> list[ProjectTemplate]:
    """Templates the user may list: latest version per family, filtered by
    visibility (workbuddy P1-1 — superuser sees all, others only templates
    they own or whose source project they can access)."""
    if user.is_superuser:
        return list_templates(db)
    return [t for t in list_templates(db) if can_access_template(db, user, t)]


def backfill_template_ownership(db: Session) -> int:
    """Attach legacy templates (created before owner_id/org_id existed) to
    their source project's owner/org, falling back to the platform admin
    (workbuddy P1-1 / P2-1)."""
    from app.services.auth import _admin_target

    rows = list(
        db.scalars(
            select(ProjectTemplate).where(
                ProjectTemplate.owner_id.is_(None), ProjectTemplate.org_id.is_(None)
            )
        )
    )
    if not rows:
        return 0
    target = _admin_target(db)
    for t in rows:
        if t.source_project_id:
            project = db.get(Project, t.source_project_id)
            if project is not None and project.owner_id is not None:
                t.owner_id = project.owner_id
                t.org_id = project.org_id
                continue
        if target is not None:
            t.owner_id, t.org_id = target[0].id, target[1].id
    db.commit()
    return len(rows)


def _primary_org_id(db: Session, user: User) -> str | None:
    """First org the user belongs to; None if the user has no org yet."""
    return db.scalar(
        select(OrganizationMember.org_id)
        .where(OrganizationMember.user_id == user.id)
        .order_by(OrganizationMember.created_at)
        .limit(1)
    )


def _last_requirement_number(db: Session, project_id: str) -> int:
    from sqlalchemy import Integer, func

    # P3-2 (WorkBuddy): numeric max — string max makes 'RQ-999' > 'RQ-1000'.
    last = db.scalar(
        select(
            func.max(func.cast(func.split_part(Requirement.code, "-", 2), Integer))
        )
        .where(
            Requirement.project_id == project_id,
            Requirement.code.op("~")(r"^[A-Z]+-[0-9]+$"),
        )
    )
    return last or 0


def _next_requirement_code(db: Session, project_id: str) -> str:
    return f"RQ-{_last_requirement_number(db, project_id) + 1:03d}"


def instantiate_project(
    db: Session, template_id: str, payload: TemplateInstantiate, user: User
) -> Project:
    tpl = get_template(db, template_id)
    snapshot = tpl.snapshot or {}

    project = Project(
        **ProjectCreate(
            name=payload.name,
            customer=payload.customer,
            industry=payload.industry or tpl.industry,
            background=payload.background,
            goals=payload.goals,
        ).model_dump(),
        source_template_id=tpl.id,
        owner_id=user.id,
        org_id=_primary_org_id(db, user),
    )
    db.add(project)
    db.flush()

    # requirements: re-number RQ-001.., mark as template-sourced, propose status
    title_to_id: dict[str, str] = {}
    # Sprint 36C: pre-compute the starting number and increment locally — the
    # old per-row `_next_requirement_code()` re-read `func.max()` on every
    # iteration (same batch defect Sprint 30 fixed in requirements/ADRs).
    next_code_number = _last_requirement_number(db, project.id) + 1
    # P3-1 (WorkBuddy): the try must cover the whole write, not just commit —
    # `db.flush()` can raise IntegrityError too, and a bare escape would 500.
    try:
        for r in snapshot.get("requirements") or []:
            req = Requirement(
                project_id=project.id,
                code=f"RQ-{next_code_number:03d}",
                category=r.get("category", "functional"),
                title=r.get("title") or "Untitled",
                description=r.get("description"),
                priority=r.get("priority", "P1"),
                source_type="template",
                confidence=1.0,
                status="proposed",
                assumption=r.get("assumption"),
            )
            db.add(req)
            db.flush()
            next_code_number += 1
            title_to_id[_normalize(req.title)] = req.id

        # blueprint
        bp = snapshot.get("blueprint")
        if bp:
            bp_data = {field: bp.get(field) for field in BLUEPRINT_FIELDS}
            db.add(SolutionBlueprint(project_id=project.id, **bp_data))

        # components: re-map requirement links by exact title match
        for c in snapshot.get("components") or []:
            linked_ids = [
                title_to_id[_normalize(t)]
                for t in (c.get("requirement_titles") or [])
                if _normalize(t) in title_to_id
            ]
            db.add(
                SolutionComponent(
                    project_id=project.id,
                    name=c.get("name") or "Untitled",
                    type=c.get("type", "backend"),
                    description=c.get("description"),
                    responsibility=c.get("responsibility"),
                    technology=c.get("technology"),
                    capabilities=list(c.get("capabilities") or []),
                    purpose=c.get("purpose"),
                    related_requirement_ids=linked_ids,
                    status="proposed",
                )
            )

        # ai design
        ad = snapshot.get("ai_design")
        if ad:
            db.add(AIDesign(project_id=project.id, **{f: ad.get(f) for f in AI_DESIGN_FIELDS}))

        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="模板实例化并发写入冲突（需求编号被占用），请重试",
        ) from None
    db.refresh(project)
    return project


def _has_content(value) -> bool:
    """A template field counts as content when it is not empty/None."""
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, dict)):
        return len(value) > 0
    return bool(value)


def template_diff(db: Session, project_id: str) -> TemplateDiffRead:
    """Diff a template-instantiated project against its source template:
    which requirements/components/blueprint/AI sections were inherited, and
    which are now missing (deleted or not yet filled) — Sprint 19-C."""
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    if not project.source_template_id:
        raise HTTPException(status_code=404, detail="项目不是模板实例化，无差异可对比")
    tpl = db.get(ProjectTemplate, project.source_template_id)
    if tpl is None:
        raise HTTPException(
            status_code=404, detail="来源模板已删除，无法对比"
        )
    snap = tpl.snapshot or {}

    # ---- requirements: template titles vs project titles ----
    tpl_reqs = snap.get("requirements") or []
    project_reqs = list(
        db.scalars(
            select(Requirement).where(Requirement.project_id == project_id)
        ).all()
    )
    tpl_titles = {_normalize(r.get("title") or "") for r in tpl_reqs}
    proj_titles = {_normalize(r.title) for r in project_reqs}
    req_matched = len(tpl_titles & proj_titles)
    req_missing = [
        r.get("title") or "Untitled"
        for r in tpl_reqs
        if _normalize(r.get("title") or "") not in proj_titles
    ]

    # ---- components: template names vs project names ----
    tpl_comps = snap.get("components") or []
    project_comps = list(
        db.scalars(
            select(SolutionComponent).where(
                SolutionComponent.project_id == project_id
            )
        ).all()
    )
    tpl_names = {_normalize(c.get("name") or "") for c in tpl_comps}
    proj_names = {_normalize(c.name) for c in project_comps}
    comp_matched = len(tpl_names & proj_names)
    comp_missing = [
        c.get("name") or "Untitled"
        for c in tpl_comps
        if _normalize(c.get("name") or "") not in proj_names
    ]

    # ---- blueprint sections ----
    bp = db.scalar(
        select(SolutionBlueprint).where(SolutionBlueprint.project_id == project_id)
    )
    tpl_bp = snap.get("blueprint") or {}
    bp_total = [f for f in BLUEPRINT_FIELDS if _has_content(tpl_bp.get(f))]
    bp_inherited = [
        f for f in bp_total if bp is not None and _has_content(getattr(bp, f, None))
    ]
    bp_missing = [f for f in bp_total if f not in bp_inherited]

    # ---- ai design sections ----
    ad = db.scalar(select(AIDesign).where(AIDesign.project_id == project_id))
    tpl_ad = snap.get("ai_design") or {}
    ad_total = [f for f in AI_DESIGN_FIELDS if _has_content(tpl_ad.get(f))]
    ad_inherited = [
        f for f in ad_total if ad is not None and _has_content(getattr(ad, f, None))
    ]
    ad_missing = [f for f in ad_total if f not in ad_inherited]

    total = len(tpl_reqs) + len(tpl_comps) + len(bp_total) + len(ad_total)
    inherited = req_matched + comp_matched + len(bp_inherited) + len(ad_inherited)
    completion = round(inherited / total, 3) if total > 0 else 1.0

    return TemplateDiffRead(
        source_template_id=tpl.id,
        template_name=tpl.name,
        template_version=tpl.version,
        completion=completion,
        requirements=TemplateDiffSection(
            template_count=len(tpl_reqs),
            project_count=len(project_reqs),
            matched=req_matched,
            missing=req_missing,
        ),
        components=TemplateDiffSection(
            template_count=len(tpl_comps),
            project_count=len(project_comps),
            matched=comp_matched,
            missing=comp_missing,
        ),
        blueprint=TemplateDiffBlueprint(
            total=len(bp_total),
            inherited=len(bp_inherited),
            missing_sections=bp_missing,
        ),
        ai_design=TemplateDiffBlueprint(
            total=len(ad_total),
            inherited=len(ad_inherited),
            missing_sections=ad_missing,
        ),
    )


def template_delete_permissions(db: Session, user: User, templates: list[ProjectTemplate]) -> dict[str, bool]:
    """批量计算既有删除权限，仅供读取提示与删除鉴权共用。"""
    if user.is_superuser:
        return {t.id: True for t in templates}
    source_ids = {t.source_project_id for t in templates if t.source_project_id}
    owned = set(db.scalars(select(Project.id).where(Project.id.in_(source_ids), Project.owner_id == user.id))) if source_ids else set()
    return {t.id: t.owner_id == user.id or t.source_project_id in owned for t in templates}

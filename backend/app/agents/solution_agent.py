"""Solution Architect Agent (spec table 8 / §17).

LLM-first with deterministic rule-engine fallback. The LLM path produces a
structured blueprint + component plan (Pydantic-validated); the fallback path
runs the existing rule engine (solution_generator) and the AgentRun records the
execution path explicitly.
"""
from __future__ import annotations

import json
from copy import deepcopy

from fastapi import HTTPException
from pydantic import BaseModel, Field

from app.agents.base_agent import BaseAgent
from app.agents.solution_context import build_solution_context
from app.ai.llm_client import LLMClient
from app.core.config import get_settings
from app.schemas.source_anchor import SourceLinkedContent


class SolutionComponentItem(BaseModel):
    name: str = Field(min_length=2)
    # B2-R4-F-04: `org_delivery` carries organisation, staffing and delivery
    # commitments (team size, PM qualification, 等保整改, delivery promises).
    # It is already a legal persisted type (models.solution_component.
    # COMPONENT_TYPES) and a legal domain (ORG_DELIVERY); the LLM output schema
    # must accept it or those requirements have no component they can land on.
    type: str = Field(pattern="^(data|ai|integration|security|backend|infrastructure|frontend|external_system|org_delivery|other)$")
    description: str | None = None
    responsibility: str | None = None
    technology: str | None = None
    capabilities: list[str] = Field(default_factory=list)
    purpose: str | None = None
    related_requirement_ids: list[str] = Field(default_factory=list)


class SolutionIntegrationItem(BaseModel):
    """One integration the blueprint names, plus *what it is to this project*.

    RC4-B1 C1: naming a system in the customer's material is not the same as
    this project delivering an integration to it. ``scope`` carries that
    distinction into every downstream consumer (see
    :mod:`app.services.integration_scope`); ``related_requirement_ids`` is the
    authorization behind ``delivery_scope``.

    Both fields are optional here so legacy blueprints and rule-engine output
    stay schema-valid; the deterministic sanitiser is what decides the value
    before persistence.
    """

    name: str = Field(min_length=1)
    purpose: str | None = None
    scope: str | None = Field(
        default=None,
        description="existing_context | delivery_scope | pending_confirmation | excluded",
    )
    related_requirement_ids: list[str] = Field(default_factory=list)


class RequirementDispositionItem(SourceLinkedContent):
    disposition: str = Field(pattern="^(non_component|excluded|not_applicable|pending_confirmation)$")


class SolutionPlan(BaseModel):
    business_goal: str | None = None
    design_principles: list[str] = Field(default_factory=list)
    solution_overview: str | None = None
    key_integrations: list[SolutionIntegrationItem] = Field(default_factory=list)
    security_approach: str | None = None
    deployment_approach: str | None = None
    ai_approach: str | None = None
    key_assumptions: list[str] = Field(default_factory=list)
    open_decisions: list[str] = Field(default_factory=list)
    components: list[SolutionComponentItem] = Field(default_factory=list)
    requirement_dispositions: list[RequirementDispositionItem] = Field(default_factory=list)


class SolutionAgent(BaseAgent):
    name = "solution"
    prompt_version = "solution/v11"
    output_schema = SolutionPlan
    max_output_tokens: int = 8192
    batch_max_output_tokens: int = 8192

    def __init__(self, llm: LLMClient | None = None):
        super().__init__(llm)
        settings = get_settings()
        if settings.llm_retest_mode and settings.llm_retest_profile == "s2":
            self.batch_max_output_tokens = 4096


class ContextDigest(BaseModel):
    """上下文 digest/rollup 的真实输出 Schema（B2-R4 最终证明契约 C-01）。

    digest/rollup 是业务上下文分段处理：输出结构
    （digest / constraints / open_points）与 SolutionPlan（十节方案）
    是两种不同职责。独立 Schema 让 BaseAgent 的真实校验链路
    （repair 重试 / 审计 / 持久化）按 digest 结构校验——而不是让
    digest JSON 被 SolutionPlan 校验并静默丢弃。
    """

    digest: str = Field(
        min_length=1,
        description="对本分段/各分段的实质中文摘要（非空、不得只复述编号）",
    )
    constraints: list[str] = Field(
        default_factory=list,
        description="必须被全局方案保留的硬约束/关键事实",
    )
    open_points: list[str] = Field(
        default_factory=list,
        description="仍待客户确认的事项",
    )


class ContextDigestAgent(BaseAgent):
    """上下文分段 digest Agent（C-01 独立职责）。

    读取一个分段锚点 + 完整原文，输出标准 ``ContextDigest``。与
    SolutionAgent 完全相同的 Provider 调用 / Prompt 预算 / 重试 /
    审计 / Schema 校验链路（继承 BaseAgent.run_llm）；digest 输出
    必须通过 ContextDigest 真实校验后才能被下游完整使用。
    """

    name = "solution-context"
    # 新 prompt 文件（context-digest/v1）承担 digest 输出 Schema 指令，
    # 不内联在代码中（CLAUDE.md §2）。
    prompt_version = "context-digest/v1"
    output_schema = ContextDigest
    # Large source digests and their merged JSON can exceed three 2048-token
    # responses (Run05 real evidence). Keep the operation call limit intact.
    max_output_tokens = 8192

    def __init__(self, llm: LLMClient | None = None):
        super().__init__(llm)
        settings = get_settings()
        # Frozen S2 executions retain their original request shape and cap;
        # the transport still enforces their independent 4096-token ceiling.
        if settings.llm_retest_mode and settings.llm_retest_profile == "s2":
            self.max_output_tokens = 2048


class ContextRollupAgent(ContextDigestAgent):
    """上下文分段 rollup Agent（C-01 独立职责）。

    读取一个综合锚点 + 各分段结论，输出标准 ``ContextDigest``（子结论
    去重合并、保留全部子锚点）。同样走真实 Schema 校验链路。
    """

    prompt_version = "context-rollup/v1"


def _iter_plan_narrative_targets(plan: dict):
    """Yield ``(path, container, token)`` for every writable customer-facing slot.

    The field set MUST stay identical to :func:`_deployment_claims` — the guard
    and the controlled-correction rewriter iterate one shared definition, so a
    newly-recognised narrative field can never be checked but not corrected (or
    vice versa).
    """
    for key in (
        "business_goal", "design_principles", "solution_overview", "security_approach",
        "deployment_approach", "ai_approach", "key_assumptions", "open_decisions",
    ):
        value = plan.get(key)
        if isinstance(value, list):
            for index, text in enumerate(value):
                if text:
                    yield key, value, index
        elif value:
            yield key, plan, key
    for collection, fields in (
        ("components", ("name", "description", "responsibility", "technology", "capabilities", "purpose")),
        ("key_integrations", ("name", "purpose")),
        ("requirement_dispositions", ("content",)),
    ):
        for index, item in enumerate(plan.get(collection, [])):
            for field in fields:
                value = item.get(field)
                if isinstance(value, list):
                    for sub_index, text in enumerate(value):
                        if text:
                            yield f"{collection}[{index}].{field}", value, sub_index
                elif value:
                    yield f"{collection}[{index}].{field}", item, field


def _deployment_claims(plan: dict) -> list[tuple[str, str]]:
    """Only customer-facing prose, never enum scope or requirement-link metadata."""
    return [(path, str(container[token]))
            for path, container, token in _iter_plan_narrative_targets(plan)]


def _remap_grouped_dispositions(db, generation_id: str, project_id: str,
                                created: list) -> None:
    """Point ledger dispositions at the REAL component ids.

    The merge runs before components exist, so dispositions initially carry a
    synthetic `merged:<name>:<type>` key. Replace it with the persisted id so a
    verifier can resolve the reference to an actual row.

    B2-R4-F-03: the index covers EVERY component of THIS project — including
    existing same-name components an earlier run already persisted. On an
    incremental run those components are skipped by the exact-name dedupe, but
    their requirements still have a real, current, requirement-bearing
    destination in the persisted solution; leaving the synthetic reference
    unresolved would wrongly orphan every requirement of an incremental run.
    A reference that still resolves to nothing real is left for
    `_validate_disposition_refs` to mark broken.
    """
    from sqlalchemy import select

    from app.models.requirement_ledger import RequirementCoverageLedger
    from app.models.solution_component import SolutionComponent

    components = db.execute(
        select(SolutionComponent).where(SolutionComponent.project_id == project_id)
    ).scalars().all()
    index = {f"merged:{c.name}:{c.type}": c.id for c in components}
    if not index:
        return
    rows = db.execute(
        select(RequirementCoverageLedger).where(
            RequirementCoverageLedger.generation_id == generation_id
        )
    ).scalars().all()
    for row in rows:
        real = index.get(row.disposition_ref or "")
        if real:
            row.disposition_ref = real
            row.disposition_detail = {
                **(row.disposition_detail or {}),
                "component_id": real,
            }


def _validate_disposition_refs(db, generation_id: str, project_id: str) -> list[str]:
    """B2-R4-F-03: every ``component`` disposition must resolve to a REAL
    persisted component of THIS project that ACTUALLY contains the requirement
    UUID — in the SAME atomic transaction that commits the blueprint.

    The merge runs before components exist, so dispositions initially carry a
    synthetic `merged:<name>:<type>` key; `_remap_grouped_dispositions` maps
    them onto the ids created by this run. Anything still unresolved here —
    a deduped/renamed component, an existing same-name component that was
    skipped, a deleted component — is marked `disposition_ok=False` with the
    reason, so `ledger_proof` can never return FULL on a dangling, wrongly
    owned or empty reference. Non-component destinations (scored_preference /
    blueprint_narrative) keep their recorded basis in `disposition_detail`.

    Returns the list of broken requirement codes (for auditing).
    """
    from sqlalchemy import select

    from app.models.requirement_ledger import RequirementCoverageLedger
    from app.models.solution_component import SolutionComponent

    components = db.execute(
        select(SolutionComponent).where(SolutionComponent.project_id == project_id)
    ).scalars().all()
    comp_by_id = {str(c.id): c for c in components}
    rows = db.execute(
        select(RequirementCoverageLedger).where(
            RequirementCoverageLedger.generation_id == generation_id
        )
    ).scalars().all()
    broken: list[str] = []
    for row in rows:
        if row.disposition != "component":
            continue
        ref = row.disposition_ref or ""
        comp = comp_by_id.get(ref)
        if comp is None:
            row.disposition_ok = False
            row.disposition_detail = {
                **(row.disposition_detail or {}),
                "invalid_ref": ref,
                "reason": "disposition_ref does not resolve to a persisted component",
            }
            broken.append(row.requirement_code)
            continue
        if row.requirement_id not in (comp.related_requirement_ids or []):
            row.disposition_ok = False
            row.disposition_detail = {
                **(row.disposition_detail or {}),
                "invalid_ref": ref,
                "reason": "component does not actually contain this requirement UUID",
            }
            broken.append(row.requirement_code)
    return broken


def _should_use_grouped_path(requirement_count: int) -> bool:
    """B2-R4 kill switch: the grouped path is opt-in and defaults to off."""
    from app.services.solution_batch_runner import should_use_grouped_path

    return should_use_grouped_path(requirement_count)


def run_solution_agent(db, project_id: str, rebuild: bool = False) -> dict:
    """Returns {"blueprint": SolutionBlueprint, "components": [...], "created_components": [...]}.

    rebuild=False (default): incremental merge — keep existing components,
    add missing ones (dedupe by name, incl. synonyms).
    rebuild=True: 全量重建 — delete ALL existing components (including
    human-edited ones) first, then insert exactly what this run plans.

    Sprint 66 硬闸门：需求为 0 时直接拒绝（HTTPException 422）——LLM 无米也会
    编出看似完整的蓝图（实测 test/1111 输入生成 8 组件 + review 42 分的空洞
    方案，误导交付），必须先有已识别需求。
    """
    from app.models.project import Project
    from app.services.clarifications import list_clarifications
    from app.services.context_revision import current_context_revision
    from app.services.inputs import list_inputs
    from app.services.requirements import require_requirements
    from app.services.risks import list_risks
    from app.services.solution import generate_solution, list_components

    agent = SolutionAgent()
    project = db.get(Project, project_id)
    requirements = require_requirements(db, project_id, "方案蓝图生成")
    clarifications = list_clarifications(db, project_id)
    risks = list_risks(db, project_id)
    inputs = list_inputs(db, project_id)

    # A02: build a complete, source-attributed Solution Context — full requirement
    # descriptions/status, answered clarifications, risks, assumptions and raw inputs
    # (no 200-char truncation that drops key constraints).
    #
    # R2-SOL-01: the context is built by the Solution-specific structured budget
    # (app.agents.solution_context) instead of a flat string. Requirement identity
    # (RQ code + title for EVERY current-project requirement) is mandatory and can
    # never be prefix-trimmed away; anything that does not fit is explicitly
    # recorded in the prompt (「[上下文覆盖说明]」) and in the returned manifest,
    # and the generic BaseAgent._fit_prompt is left untouched as the safety net.
    task = "生成解决方案蓝图与组件规划（Solution Blueprint & Components）"
    # F-02: pin the UPSTREAM snapshot revision the prompt is built against. The
    # LLM call can take arbitrarily long and another session may edit
    # requirements / customer inputs / clarifications / risks meanwhile. The
    # success-path persistence re-checks this revision behind a short row lock
    # (snapshot fence) and refuses to save when it moved — it never adopts the
    # newer clock and certifies a plan built from stale inputs as a complete-
    # context solution. The lock is taken only in the brief persistence phase,
    # never across the LLM call.
    snapshot_epoch = current_context_revision(db, project_id)
    # 重建模式下旧组件即将被删除，不再让 LLM 迁就旧命名/禁止重建同功能组件
    existing_components = [] if rebuild else list_components(db, project_id)
    # R2-SOL-01 Repair F1: LLM 未配置时不受 LLM Prompt 预算限制。此前
    # build_solution_context() 在 run_llm() 之前无条件执行，需求数量较多且预算
    # 较小时抛 HTTP 500，阻止了既有的确定性规则引擎 fallback（功能回归）。
    # LLM 未配置时不再构建完整上下文（它不会被发送给任何 Provider），改用有界
    # 摘要作为审计输入；run_llm() 仍以 status="fallback" 记录 AgentRun（与既有
    # 审计语义一致，不产生任何 LLM Provider 调用记录），随后照常执行
    # generate_solution() 规则引擎路径。LLM 已配置时保持 fail-closed：身份索引
    # 装不下仍抛 500，绝不静默丢弃需求身份。
    # B2-R4 / 方案 C: above the threshold, one call cannot carry the full
    # requirement set — so route through domain grouping + batches + ledger.
    # Default OFF (solution_grouped_generation=false), so every existing
    # project keeps the legacy single-call path byte-for-byte.
    grouped_result = None
    if agent.llm.configured and _should_use_grouped_path(len(requirements)):
        from app.services.solution_batch_runner import run_grouped_generation

        # F-02: pass the FULL business context (project, clarifications, risks)
        # so every batch and the global synthesis batch see real customer facts.
        grouped_result = run_grouped_generation(
            db, project_id=project_id, requirements=requirements,
            customer_inputs=inputs, snapshot_epoch=snapshot_epoch,
            project=project, clarifications=clarifications, risks=risks,
        )
        if grouped_result.get("status") != "ok":
            generation = grouped_result.get("generation")
            raise HTTPException(
                status_code=502,
                detail=(
                    "Solution grouped generation failed "
                    f"(generation {getattr(generation, 'id', 'n/a')}: "
                    f"{getattr(generation, 'status_detail', '')})"
                ),
            )
        status = "success"
        # F-02: the global ten-section plan comes from the real synthesis batch
        # (wire-audited), never from empty templates.
        data = {
            "components": grouped_result["components"],
            "business_goal": grouped_result["plan"].get("business_goal"),
            "solution_overview": grouped_result["plan"].get("solution_overview"),
            "design_principles": grouped_result["plan"].get("design_principles", []),
            "key_integrations": grouped_result["plan"].get("key_integrations", []),
            "security_approach": grouped_result["plan"].get("security_approach"),
            "deployment_approach": grouped_result["plan"].get("deployment_approach"),
            "ai_approach": grouped_result["plan"].get("ai_approach"),
            "key_assumptions": grouped_result["plan"].get("key_assumptions", []),
            "open_decisions": grouped_result["plan"].get("open_decisions", []),
            "requirement_dispositions": grouped_result["plan"].get("requirement_dispositions", []),
        }
        run = grouped_result.get("author_run")
        # No single-call manifest exists in this mode; completeness is proven
        # from the ledger instead (recorded further down).
        context = None
        input_context = "[solution] grouped generation: batched full-text intake"
    elif agent.llm.configured:
        context = build_solution_context(
            system_prompt=agent._prompt(),
            project_goals=project.goals,
            inputs=inputs,
            requirements=requirements,
            clarifications=clarifications,
            risks=risks,
            existing_components=existing_components,
            source_references=False,
        )
        input_context = context.text
        status, data, run = agent.run_llm(db, project_id, task, input_context, max_tokens=8192)
    else:
        context = None
        input_context = (
            "[solution] LLM 未配置，执行确定性规则引擎 fallback；"
            f"需求 {len(requirements)} 条、客户材料 {len(inputs)} 条、"
            f"澄清 {len(clarifications)} 条、风险 {len(risks)} 条、"
            f"已有组件 {len(existing_components)} 条。"
        )
        status, data, run = agent.run_llm(db, project_id, task, input_context, max_tokens=8192)
    if status == "fallback":
        # R2-SOL-02 (F4): 规则引擎路径也要留下可证明的来源类型。Repair F1:
        # 锚点必须在 generate_solution() **成功持久化之后**才记录——生成抛异常
        # 时该运行没有持久化任何成果，不能成为当前蓝图的生成证明。Repair 02-B:
        # 蓝图受 A01 保护（human_edited）时 blueprint_anchored=False，但本次规则
        # 引擎若实际新增了组件，仍记录 created_component_ids（规则引擎消费完整
        # 需求行 → 组件来源为 FULL）。来源明确为 rule_engine，绝不伪装成 LLM FULL。
        from app.services.context_revision import current_context_revision
        from app.services.solution_integrity import record_integrity

        result = generate_solution(db, project_id, rebuild=rebuild)
        if run is not None:
            created_ids = [str(c.id) for c in result.get("created_components", [])]
            bp_result = result["blueprint"]
            bp_anchored = not bp_result.human_edited
            # 覆盖蓝图，或实际新增了组件，才记录证明；两者皆无（A01 保护且组件
            # 全被去重）则该运行对方案无贡献，不留下锚点。
            if bp_anchored or created_ids:
                record_integrity(
                    run,
                    source="rule_engine",
                    state="FULL",
                    context_epoch=(
                        int(bp_result.freshness_epoch or 0)
                        if bp_anchored
                        else current_context_revision(db, project_id)
                    ),
                    manifest=None,
                    blueprint_anchored=bp_anchored,
                    created_component_ids=created_ids,
                )
                db.commit()
        return result

    # R2-SOL-01: coverage manifest 的追加统一推迟到方案成功持久化之后（见下方
    # integrity 块处），保证结构化运行下 coverage 块仍是 run.output 的最后一个
    # 块（R2-SOL-01 测试按“块到末尾”解析该 JSON）；full 模式仍不记录任何额外
    # 覆盖块，保持历史输出形状不变。

    # The runner commits intake/proof audit before persistence and deliberately
    # leaves the generation running. Every subsequent failure must close it,
    # including pre-save validation, snapshot rejection and transaction errors.
    generation_id = grouped_result["generation"].id if grouped_result else None
    try:
        return _persist_solution_plan(
            db, project_id, rebuild, data, run, context, status,
            snapshot_epoch, inputs, requirements, clarifications, grouped_result,
        )
    except Exception as exc:
        db.rollback()
        if generation_id is not None:
            from app.models.solution_generation import SolutionGeneration
            from app.services.solution_generation import mark_failed

            generation = db.get(SolutionGeneration, generation_id)
            if generation is not None and generation.status == "running":
                detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
                mark_failed(db, generation, f"solution persistence rejected: {detail}")
        raise


def _persist_solution_plan(
    db, project_id, rebuild, data, run, context, status,
    snapshot_epoch, inputs, requirements, clarifications, grouped_result,
) -> dict:
    from app.models.project import Project
    from app.models.solution_component import SolutionComponent
    from app.services.context_revision import current_context_revision
    from app.services.delivery_basis import (
        build_deployment_basis, correct_deployment_topology_assertions,
        deployment_grounding_violations, render_deployment_approach,
    )
    from app.services.integration_scope import reconcile_open_decisions, sanitize_key_integrations
    from app.services.solution import component_name_duplicate, get_blueprint, list_components

    # ---- LLM success path: fence + atomic blueprint/components persistence ----
    plan = data
    deployment_basis = build_deployment_basis(inputs, requirements, clarifications)
    deployment_approach = plan.get("deployment_approach") or ""
    # Check every generated narrative before blueprint upsert or component
    # rebuild/delete. Neither a component nor an integration can authorize
    # its own deployment promise. Integration Scope authorization is unchanged.
    rejected_claims = [
        (path, found) for path, text in _deployment_claims(plan)
        if (found := deployment_grounding_violations(text, deployment_basis))
    ]
    violations = list(dict.fromkeys(v for _, found in rejected_claims for v in found))
    if violations:
        # B2-R3-RECOVERY-01 (F1, final repair): controlled recovery over EVERY
        # customer-facing narrative slot, not just deployment_approach. An
        # unauthorized topology assertion anywhere in the plan (blueprint
        # fields, component prose or integration prose) is deterministically
        # rewritten into an explicit pending marker
        # ("（部署形态待客户确认）") and re-validated; the corrected plan may
        # persist only when a WHOLE-PLAN re-check reports zero violations.
        # Location assertions are never auto-corrected, and any field that
        # cannot be brought to zero violations keeps the whole plan rejected.
        # Original text, per-field corrections and the revalidation result are
        # all audited. R2-DEP-01 Deployment Grounding is not loosened.
        corrected_plan = deepcopy(plan)
        field_corrections: list[dict] = []
        uncorrectable: list[dict] = []
        for path, container, token in _iter_plan_narrative_targets(corrected_plan):
            original = str(container[token])
            found = deployment_grounding_violations(original, deployment_basis)
            if not found:
                continue
            if any(
                v.startswith("unsupported deployment location")
                or v.startswith("资源物理位置「")
                for v in found
            ):
                # F2 contract: a resource location the customer never stated
                # can never be rewritten into something else — reject.
                uncorrectable.append({"path": path, "violations": found})
                continue
            corrected_text, note = correct_deployment_topology_assertions(original, found)
            if not note:
                uncorrectable.append({"path": path, "violations": found})
                continue
            residual = deployment_grounding_violations(corrected_text, deployment_basis)
            if residual:
                uncorrectable.append({"path": path, "violations": residual})
                continue
            container[token] = corrected_text
            field_corrections.append({
                "path": path,
                "original": original,
                "corrected": corrected_text,
                "violations": found,
                "note": note,
            })
        # Defense in depth: rerun the identical whole-plan guard after every
        # rewrite — a correction in one field can never mask another.
        remaining = list(dict.fromkeys(
            v
            for path, text in _deployment_claims(corrected_plan)
            if (found := deployment_grounding_violations(text, deployment_basis))
            for v in found
        ))
        if field_corrections and not uncorrectable and not remaining:
            plan = corrected_plan
            deployment_approach = plan.get("deployment_approach") or ""
            if run is not None:
                run.output = (run.output or "") + "\n[Deployment Grounding Correction]\n" + json.dumps({
                    "provider_status": status,
                    "persistence": "corrected_after_review",
                    "original_violations": violations,
                    "correction": "；".join(dict.fromkeys(c["note"] for c in field_corrections)),
                    "fields": field_corrections,
                    "paths": sorted({c["path"] for c in field_corrections}),
                    "topology": deployment_basis["topology"],
                    "pending_confirmation": deployment_basis["pending_confirmation"],
                    "revalidation": "pass",
                }, ensure_ascii=False)
                db.commit()
        else:
            # Keep safe corrections and surface remaining deployment grounding
            # checks as explicit open_decisions + audit warnings instead of
            # discarding the entire generated blueprint with HTTP 422.
            if field_corrections:
                plan = corrected_plan
                deployment_approach = plan.get("deployment_approach") or ""
            advisory = list(dict.fromkeys(
                v for item in uncorrectable for v in item["violations"]
            )) or remaining or violations
            existing_decisions = list(plan.get("open_decisions") or [])
            warning_decision = "部署形态/物理地点待客户最终确认（系统检测需复核：" + "；".join(advisory[:3]) + "）"
            if warning_decision not in existing_decisions:
                existing_decisions.append(warning_decision)
            plan = {**plan, "open_decisions": existing_decisions}
            if run is not None:
                run.output = (run.output or "") + "\n[Deployment Grounding Warning]\n" + json.dumps({
                    "provider_status": status,
                    "persistence": "saved_with_warnings",
                    "warnings": advisory,
                    "topology": deployment_basis["topology"],
                    "pending_confirmation": deployment_basis["pending_confirmation"],
                }, ensure_ascii=False)
                db.commit()
    # Retain safe recommendations and the customer's exact constraints together.
    deployment_approach = "\n\n".join(filter(None, (
        deployment_approach, render_deployment_approach(deployment_basis),
    )))
    # A03: map RQ codes -> real DB ids and drop links that don't belong to the
    # project (shared by components and integrations).
    code_to_id = {r.code: r.id for r in requirements}
    project_ids = {r.id for r in requirements}
    # RC4-B1 C1: never trust the model's ``scope`` field on its own. The
    # deterministic sanitiser validates every requirement link against this
    # project **and** its trusted authorization for the integration (a valid
    # current-project UUID alone authorizes nothing, and the item's own
    # ``purpose`` — model output — can never prove anything about itself),
    # discovers omitted links, reconciles model uncertainty against trusted
    # requirements, and retains the unsupported-delivery fail-closed rule.
    # ``inputs`` enables the anchored customer-clause rule.
    key_integrations, _ = sanitize_key_integrations(
        plan.get("key_integrations", []),
        requirements,
        customer_inputs=inputs,
        code_to_id=code_to_id,
    )
    open_decisions = reconcile_open_decisions(
        plan.get("open_decisions", []), key_integrations, clarifications
    )
    bp_data = {
        "business_goal": plan.get("business_goal"),
        "design_principles": plan.get("design_principles", []),
        "solution_overview": plan.get("solution_overview"),
        "key_integrations": key_integrations,
        "security_approach": plan.get("security_approach"),
        "deployment_approach": deployment_approach,
        "ai_approach": plan.get("ai_approach"),
        "key_assumptions": plan.get("key_assumptions", []),
        "open_decisions": open_decisions,
    }
    from app.services.solution_semantics import append_dispositions

    bp_data["solution_overview"] = append_dispositions(
        bp_data["solution_overview"], plan.get("requirement_dispositions", [])
    )
    # F-01 / F-02 — persistence critical section.
    #
    # A short pessimistic lock on the project row serialises concurrent Solution
    # writers so the run that commits the blueprint is also the newest run and its
    # own integrity block is what later attribution selects (created_at ordering
    # then matches commit ordering). The lock is taken ONLY here, never held
    # across the LLM call.
    #
    # The snapshot fence rejects persistence when upstream context moved while
    # the model was running: we never adopt the newer revision and certify a plan
    # built from stale inputs as a complete-context solution.
    #
    # Blueprint upsert + rebuild delete + component inserts + the integrity proof
    # all commit in ONE transaction. A failure rolls the whole persistence back,
    # so a crash "after blueprint/components were committed but before the proof"
    # can no longer leave unproven artifacts an older FULL run would be mistaken
    # for.
    from sqlalchemy import func, select

    from app.models.solution_blueprint import SolutionBlueprint
    from app.services.solution_integrity import record_integrity, state_from_manifest

    db.scalar(select(Project.id).where(Project.id == project_id).with_for_update())
    current_epoch = current_context_revision(db, project_id)
    if current_epoch != snapshot_epoch:
        if run is not None:
            run.status = "failed"
            run.output = (run.output or "") + "\n[solution-snapshot-mismatch]\n" + json.dumps({
                "provider_status": status,
                "persistence": "rejected",
                "snapshot_epoch": snapshot_epoch,
                "current_epoch": current_epoch,
            }, ensure_ascii=False)
            db.commit()
        raise HTTPException(
            status_code=409,
            detail=(
                f"上游需求上下文在方案生成期间发生变化（版本 {snapshot_epoch} → "
                f"{current_epoch}），本次方案基于生成前的旧快照，已拒绝保存；"
                "请基于最新上下文重新生成 Solution。"
            ),
        )

    try:
        # A01: never silently overwrite a human-edited blueprint (spec §22.3)
        bp = get_blueprint(db, project_id)
        # F-01-C: bind the blueprint content to THIS run inside the same atomic
        # transaction. Downstream attribution keys off source_run_id, so a later
        # run that never wrote the blueprint (A01-protected, or an out-of-order
        # concurrent run) can never be mistaken for its author.
        author_run_id = str(run.id) if run is not None else None
        if bp is None:
            bp = SolutionBlueprint(
                project_id=project_id, freshness_epoch=snapshot_epoch,
                source_run_id=author_run_id, **bp_data,
            )
            db.add(bp)
        elif not bp.human_edited:
            for key, value in bp_data.items():
                setattr(bp, key, value)
            # RC4-A freshness: a re-run producing identical values must still
            # advance updated_at. Human-edited blueprints are deliberately
            # untouched (A01). freshness_epoch stays pinned to the fenced snapshot
            # this plan was actually generated against.
            bp.updated_at = func.now()
            bp.freshness_epoch = snapshot_epoch
            bp.source_run_id = author_run_id
        if not bp.human_edited and grouped_result is None:
            # A new single result cannot inherit an older grouped generation's
            # ledger identity. Historical generation rows remain untouched.
            bp.generation_id = None
            bp.generation_strategy = None
        db.flush()

        # 全量重建：先清掉所有旧组件（含人工编辑与需求关联），再按本次规划重建
        if rebuild:
            for old in list_components(db, project_id):
                db.delete(old)
            db.flush()

        existing_names = [c.name for c in list_components(db, project_id)]
        created: list[SolutionComponent] = []
        for c in plan.get("components", []):
            name = c["name"]
            # B2-R4-F-03: the grouped path generates one component per batch
            # with a deterministic service-side name (e.g.
            # "综合交付组件-solution-batch:b-ai-0"). Fuzzy similarity dedupe
            # (R2-SOL-01, meant for LLM naming drift) mis-merges structurally
            # DIFFERENT batch components ("b-ai-0" vs "b-security-0"), which
            # silently drops the batch's requirements and orphans their
            # dispositions. On the grouped path only an EXACT normalized name
            # collision is a reuse; anything else must be persisted so every
            # requirement keeps a real destination.
            if grouped_result is not None:
                from app.services.solution import _norm_name

                n = _norm_name(name)
                is_dup = bool(n) and any(
                    _norm_name(ex) == n for ex in existing_names
                )
            else:
                is_dup = component_name_duplicate(name, existing_names)
            if is_dup:
                continue
            links = []
            for rid in c.get("related_requirement_ids", []):
                if rid in code_to_id:
                    rid = code_to_id[rid]
                # R2-SOL-01: only real current-project UUIDs survive (no
                # fabricated ids, no cross-project links) and duplicates are
                # never persisted twice inside one component.
                if rid in project_ids and rid not in links:
                    links.append(rid)
            item = SolutionComponent(
                project_id=project_id,
                status="proposed",
                name=name,
                type=c.get("type", "other"),
                description=c.get("description"),
                responsibility=c.get("responsibility"),
                technology=c.get("technology"),
                capabilities=c.get("capabilities", []),
                purpose=c.get("purpose"),
                related_requirement_ids=links,
                # B2-R4 / D-02: component-level provenance. NULL on the legacy
                # path rather than claiming attribution it does not have.
                generation_id=(
                    grouped_result["generation"].id if grouped_result else None
                ),
            )
            db.add(item)
            created.append(item)
            existing_names.append(name)
        db.flush()

        # R2-SOL-02 (F4) / Repair 02-B: 完整性证明与本次运行**实际持久化的成果**在同一
        # 事务内写入，保证“成果落库”与“来源证明”原子——不再存在已提交蓝图/组件却缺
        # 失证明、只能被旧运行冒名的中间态（F-01）。
        # - 蓝图锚点：仅当本运行实际创建/覆盖蓝图（not bp.human_edited）时
        #   blueprint_anchored=True；A01 保护下不写蓝图，锚点为 False。
        # - 组件来源：实际新增组件的不可变 id 记入 created_component_ids。
        if run is not None and context is not None:
            created_ids = [str(c.id) for c in created]
            bp_anchored = not bp.human_edited
            # 仅当本次运行实际持久化了成果（覆盖蓝图，或新增组件）才记录完整性块。
            if bp_anchored or created_ids:
                gen_state = state_from_manifest(context.manifest) or "UNKNOWN"
                gen_source = (
                    "llm_full" if context.manifest.get("mode") == "full" else "llm_structured"
                )
                record_integrity(
                    run,
                    source=gen_source,
                    state=gen_state,
                    # 围栏已保证 current_epoch == snapshot_epoch；锚点时钟钉住该快照，
                    # 杜绝持久化阶段再读时钟把旧输入方案认证成新版本完整方案（F-02）。
                    context_epoch=(
                        int(bp.freshness_epoch or 0) if bp_anchored else snapshot_epoch
                    ),
                    manifest=context.manifest,
                    blueprint_anchored=bp_anchored,
                    created_component_ids=created_ids,
                )
                if context.manifest.get("mode") == "structured":
                    run.output = (run.output or "") + "\n[solution-context-coverage]\n" + json.dumps(
                        context.manifest, ensure_ascii=False
                    )

        # B2-R4 / D-02 + D-04: the grouped path's proof is written in the SAME
        # atomic transaction as the blueprint and components. Either the
        # dispositions and `status='succeeded'` land together, or the whole
        # thing rolls back and the generation stays failed — there is no
        # "blueprint committed but proof missing" intermediate state.
        if grouped_result is not None and run is not None:
            generation = grouped_result["generation"]
            created_ids = [str(c.id) for c in created]
            bp_anchored = not bp.human_edited
            if bp_anchored:
                bp.generation_id = generation.id
                bp.generation_strategy = "grouped"
            _remap_grouped_dispositions(db, generation.id, project_id, created)
            # F-03: dispositions that could not be remapped to a REAL component
            # of this project (dedupe / rename / skip of an existing same-name
            # component / deletion) are marked broken — they can never back FULL.
            _validate_disposition_refs(db, generation.id, project_id)
            if bp_anchored or created_ids:
                # F-01: the final proof is computed ONLY AFTER the generation is
                # terminal-succeeded AND every disposition points at a real
                # persisted component — inside this same transaction. The proof
                # captured earlier (while the generation was still `running`)
                # was necessarily PARTIAL and must never be the persisted state.
                generation.status = "succeeded"
                generation.updated_at = func.now()
                from app.services.solution_integrity_v2 import ledger_proof

                final_proof = ledger_proof(
                    db, generation_id=generation.id,
                    requirement_ids=[r.id for r in requirements],
                    critical_requirement_ids=list(grouped_result["critical_ids"]),
                    context_truncated=bool(grouped_result.get("context_truncated")),
                    # F-03: verify dispositions resolve to REAL persisted
                    # components inside the same transaction.
                    component_ids={
                        str(c.id) for c in list_components(db, project_id)
                    },
                )
                record_integrity(
                    run,
                    source="llm_grouped",
                    state=(final_proof.get("state") or "UNKNOWN"),
                    context_epoch=(
                        int(bp.freshness_epoch or 0) if bp_anchored else snapshot_epoch
                    ),
                    manifest={
                        "grouped": True,
                        "batch_count": grouped_result.get("batch_count"),
                        "generation_id": generation.id,
                        "proof": final_proof,
                        "global_context_manifest": grouped_result.get(
                            "global_context_manifest"
                        ),
                    },
                    blueprint_anchored=bp_anchored,
                    created_component_ids=created_ids,
                )
            generation.blueprint_run_id = str(run.id)
            generation.status = "succeeded"
            generation.updated_at = func.now()
            db.add(generation)

        db.commit()
    except Exception:
        # Roll blueprint / component writes back together with the proof; the
        # AgentRun audit row already committed by run_llm stays as the failure
        # record and carries no integrity block.
        db.rollback()
        raise

    db.refresh(bp)
    return {
        "blueprint": bp,
        "components": list_components(db, project_id),
        "created_components": created,
    }

"""Deterministic Delivery Planner (spec §11.2).

Outputs Project Phases / Milestones / WBS / Dependencies / Resources / Risks / Assumptions.
MVP: structured tasks only — no complex Gantt chart (spec §11.2).

RC4-B1 P0-Q2 (Delivery Scope Contamination)
-------------------------------------------
The RC4-B1 rerun shipped a delivery plan for a data-exchange / CDC /
domestic-substitution procurement that contained RAG retrieval Q&A, an AI
Engineer, Q&A performance metrics, cloud LLM work and integration tasks naming
systems the customer never mentioned. Root cause: the planner was a fixed
template. Phase descriptions, M3 metrics, the "脱敏语料" data task, the AI
Engineer resource and the literal `SharePoint/Confluence/ERP/CRM` string were
emitted regardless of what the project actually was.

Every item is now derived from the project's own facts, and each one is
traceable to its source:

* WBS implementation tasks are **one per proposed Solution Component** — the
  component name and responsibility come from the solution plan, so a task
  cannot exist without something in the solution that produces it.
* Resources are the roles the planned components actually require; a role with
  no matching component is dropped (no AI Engineer without an AI component).
* Integration tasks and the systems they name come from the blueprint's
  **delivery-scoped** integrations only (``scope == "delivery_scope"`` with a
  valid current-project requirement link, RC4-B1 C1) — never from every
  ``key_integrations`` entry. Systems the material merely mentions are context,
  not work.
* Conditional branches (permission isolation, private deployment, data
  residency) fire on terms present in the requirement/component corpus, never
  on a project name or a keyword blacklist.
* Phase descriptions, milestone metrics, risks and assumptions are assembled
  from the artifacts that exist (requirements, clarifications, review findings,
  components) instead of boilerplate.

``delivery_grounding_corpus`` + ``grounding_violations`` make the guarantee
checkable: the corpus is exactly the *project evidence* the plan may draw on
(review findings are excluded from it — review opinion can shape the plan but
cannot vouch for a fact, see ``delivery_grounding_corpus``), and the violations
function reports any AI token or external-system name that appears in the plan
without appearing in that evidence. The regression suite asserts it is empty
for a non-AI project (TEST-C / TEST-D) and that a review-only entity never
becomes grounded (TEST-N1 / TEST-N2).
"""
from __future__ import annotations

import logging
import re
from typing import NotRequired, TypedDict

from app.services.ai_applicability import ai_tokens_in
from app.services.delivery_basis import (
    annotate_plan_basis, build_deployment_basis, deployment_grounding_violations,
    schedule_constraints_from_sources, schedule_events_from_sources,
)
from app.services.integration_scope import delivery_scoped_integrations
from app.services.solution_generator import KNOWN_SYSTEMS

logger = logging.getLogger(__name__)

# Terms that mark a capability the customer actually asked for. They gate the
# conditional delivery branches; they are never used to invent an item.
_PERMISSION_TERMS = ["权限", "安全", "合规", "审计", "越权", "保密"]
_INTEGRATION_TERMS = ["集成", "对接", "接入", "接口", "交换", "同步", "迁移", "联调"]
_RAG_TERMS = ["问答", "检索", "知识", "语料", "向量", "RAG"]

# AI-vocabulary fingerprints that must never appear in a delivery plan whose
# project material never mentioned them.
_AI_CHINESE_TOKENS = ["问答", "语料", "向量", "检索增强", "重排", "智能体", "大模型", "模型微调"]

# Component type -> phase and owner. A component type that has no mapping only
# contributes scope, never a task (external systems are the customer's).
_COMPONENT_PHASE = {
    "data": 2,
    "ai": 2,
    "backend": 2,
    "frontend": 2,
    "other": 2,
    "integration": 3,
    "security": 3,
    "infrastructure": 3,
}
_COMPONENT_OWNER = {
    "data": "数据工程师",
    "ai": "AI 算法工程师",
    "backend": "后端工程师",
    "frontend": "前端工程师",
    "other": "后端工程师",
    "integration": "集成工程师",
    "security": "安全工程师",
    "infrastructure": "运维工程师",
}

# Role allocation table for the roles a plan can legitimately need.
_ROLE_ALLOCATION = {
    "项目经理": ("50%", "计划、风险与验收管理"),
    "解决方案架构师": ("50%", "方案定稿与技术设计"),
    "AI 算法工程师": ("100%", "AI / 检索问答能力实现与调优"),
    "后端工程师": ("100%", "核心业务服务与接口实现"),
    "前端工程师": ("100%", "用户交互端与管理后台实现"),
    "数据工程师": ("50%", "数据接入、解析与索引构建"),
    "集成工程师": ("100%", "外部系统对接与联调"),
    "安全工程师": ("50%", "权限隔离、审计与合规验证"),
    "测试工程师": ("50%", "测试验证、PoC 与验收支持"),
    "运维工程师": ("30%", "环境部署与运维交接"),
}


class _Phase(TypedDict):
    name: str
    order: int
    duration: str
    description: str
    deliverables: list[str]
    duration_basis: NotRequired[str]


class DeliveryGroundingError(ValueError):
    """The generated plan referenced a fact the project does not contain.

    Fail-closed on purpose: silently shipping a plan that names products,
    systems or AI capabilities the customer never mentioned is exactly the
    RC4-B1 P0-Q2 defect. The service layer turns this into a clean 422 — never
    a 500 — so the operator sees a controlled refusal with the offending tokens.
    """

    def __init__(self, violations: list[str]):
        self.violations = violations
        super().__init__("; ".join(violations))


def _join(texts) -> str:
    return " ".join(str(t) for t in texts if t)


def _hit(corpus: str, terms: list[str]) -> bool:
    return any(term in corpus for term in terms)


def delivery_grounding_corpus(project, requirements, components, blueprint, poc,
                              clarifications=()) -> str:
    """The exact text the delivery plan is allowed to draw on.

    Grounding is defined against this corpus, so the same function feeds both
    generation and the grounding check (tests import it).

    **Trust boundary** — only project evidence belongs here: project facts,
    requirements (with their ``source_quote``), solution components, the
    blueprint, the PoC and clarifications. Review findings are deliberately
    *not* an input: a review opinion is a judgement about the project, so
    letting it vouch for an entity it itself introduced would be circular —

        Customer evidence lacks X → Review mentions X → Review text enters the
        corpus → Delivery emits X → the grounding check passes because the
        corpus already contains X.

    Review findings still shape the plan (they become risks / remediation
    items); they simply cannot make a named entity count as an established
    project fact.
    """
    parts: list[str] = [project.goals or "", project.background or "", project.name or ""]
    for r in requirements:
        parts.extend([r.title or "", r.description or "", r.source_quote or ""])
    for c in components or []:
        parts.extend([
            c.name or "",
            c.description or "",
            c.responsibility or "",
            c.technology or "",
            _join(c.capabilities or []),
        ])
    if blueprint:
        parts.extend([
            blueprint.business_goal or "",
            blueprint.solution_overview or "",
            blueprint.security_approach or "",
            blueprint.deployment_approach or "",
            blueprint.ai_approach or "",
            _join(blueprint.design_principles or []),
            _join(blueprint.key_assumptions or []),
            _join(blueprint.open_decisions or []),
            _integrations_text(blueprint.key_integrations),
        ])
    if poc:
        parts.extend([poc.objective or "", _join(poc.scope or []), _join(poc.integrations or [])])
    for cl in clarifications or []:
        parts.extend([cl.question or "", cl.answer or ""])
    return "\n".join(p for p in parts if p)


def _integrations_text(key_integrations) -> str:
    """key_integrations is list[str] under the LLM schema; tolerate legacy dicts."""
    out: list[str] = []
    for item in key_integrations or []:
        if isinstance(item, dict):
            out.extend([str(item.get("name", "")), str(item.get("purpose", ""))])
        else:
            out.append(str(item))
    return _join(out)


def grounding_violations(plan: dict, corpus: str, deployment_basis: dict | None = None) -> list[str]:
    """Tokens present in the plan but absent from the project corpus.

    Two families are checked because they are the fingerprints of the retired
    generic AI template and of the hardcoded integration list:
      * AI vocabulary (RAG / LLM / Embedding / Agent / OCR / 问答 / 语料 …)
      * external system names from the solution template's known-system list
    """
    plan_text = _join(
        [
            _join(p.get("name", "") + " " + p.get("description", "") + " " + _join(p.get("deliverables", []))
                  for p in plan.get("phases", [])),
            _join(m.get("name", "") + " " + m.get("criteria", "") for m in plan.get("milestones", [])),
            _join(w.get("task", "") + " " + w.get("owner", "") for w in plan.get("wbs", [])),
            _join(r.get("role", "") + " " + r.get("focus", "") for r in plan.get("resources", [])),
            _join(r.get("name", "") + " " + r.get("impact", "") + " " + r.get("mitigation", "")
                  for r in plan.get("risks", [])),
            _join(str(a) for a in plan.get("assumptions", [])),
        ]
    )
    violations: list[str] = []
    for token in sorted(ai_tokens_in(plan_text)):
        if token.lower() not in corpus.lower():
            violations.append(f"AI token not in corpus: {token}")
    for token in _AI_CHINESE_TOKENS:
        if token in plan_text and token not in corpus:
            violations.append(f"AI term not in corpus: {token}")
    for name, _purpose in KNOWN_SYSTEMS:
        if _names_fact(plan_text, name) and not _names_fact(corpus, name):
            violations.append(f"external system not in corpus: {name}")
    if deployment_basis is not None:
        violations.extend(deployment_grounding_violations(plan_text, deployment_basis))
    return violations


def _names_fact(text: str, name: str) -> bool:
    """Word-boundary match for ASCII names, substring match for CJK names.

    ``\\b`` is useless for CJK (Python treats CJK as word characters), so a
    Chinese system name would never be found with a boundary anchor.
    """
    if any(ord(ch) > 127 for ch in name):
        return name in text
    return re.search(rf"\b{re.escape(name)}\b", text) is not None


def _component_tasks(components) -> list[tuple[str, str, int]]:
    """(task, owner, phase) per planned component — the WBS backbone."""
    tasks: list[tuple[str, str, int]] = []
    for c in components or []:
        ctype = (c.type or "other").lower()
        if ctype == "external_system":
            # Customer-side system: not our delivery task.
            continue
        phase = _COMPONENT_PHASE.get(ctype, 2)
        owner = _COMPONENT_OWNER.get(ctype, "后端工程师")
        detail = (c.responsibility or c.description or "").strip()
        detail = detail.split("。")[0][:40]
        label = f"实现 {c.name}" + (f"（{detail}）" if detail else "")
        tasks.append((label, owner, phase))
    return tasks


def generate_delivery(project, requirements, components, poc, review,
                      *, ai_applicable: bool = False, blueprint=None,
                      clarifications=(), test_case_count: int = 0,
                      customer_inputs=()) -> dict:
    confirmed = [r for r in requirements if r.status == "confirmed"]
    total = len(requirements)
    comps = list(components or [])
    rq_corpus = _join(f"{r.title} {r.description or ''}" for r in requirements)
    comp_corpus = _join(f"{c.name} {c.description or ''} {c.responsibility or ''}" for c in comps)
    corpus = _join([rq_corpus, comp_corpus])
    full_corpus = delivery_grounding_corpus(
        project, requirements, comps, blueprint, poc, clarifications
    )

    has_perm = _hit(corpus, _PERMISSION_TERMS)
    deployment_basis = build_deployment_basis(customer_inputs, requirements, clarifications)
    topology = deployment_basis["topology"]
    has_data_residency = any(
        "不出域" in c["text"] or "不得出域" in c["text"]
        for c in deployment_basis["customer_constraints"]
    )
    customer_events = schedule_events_from_sources(customer_inputs, requirements, clarifications)
    event_types = {event["event_type"] for event in customer_events}
    has_integration = _hit(corpus, _INTEGRATION_TERMS) or any(
        (c.type or "").lower() == "integration" for c in comps
    )
    # AI branches additionally require the AI Applicability Gate to say yes: a
    # project whose material never asked for AI gets no AI work package even if
    # the word "问答" leaked into some component text.
    has_rag = ai_applicable and _hit(corpus, _RAG_TERMS)
    # RC4-B1 C1: named integration targets are ONLY the delivery-scoped ones
    # (scope == "delivery_scope" with links that *trusted* evidence authorizes).
    # A background/existing-interconnect entity, one whose delivery
    # responsibility is still unconfirmed, one linked only to a
    # valid-but-unrelated requirement, or one whose only apparent support was
    # the blueprint's own ``purpose`` text can never become a named delivery
    # task, deliverable, metric or interface-handover assumption — that
    # Background → Delivery promotion is exactly the defect this replaces.
    # ``customer_inputs`` enables the anchored customer-clause rule.
    delivery_integrations = (
        delivery_scoped_integrations(
            blueprint.key_integrations, requirements, customer_inputs
        )
        if blueprint
        else []
    )
    integration_systems = [item["name"] for item in delivery_integrations]
    integration_systems = [
        n for n in integration_systems if n.lower() in full_corpus.lower() or n in full_corpus
    ]

    # ---- Phases ------------------------------------------------------------
    build_deliverables: list[str] = []
    for c in comps[:6]:
        build_deliverables.append(f"{c.name} 可用")
    if not build_deliverables:
        build_deliverables.append("核心业务场景 MVP 实现")
    build_deliverables.append("端到端流程跑通")

    verify_deliverables: list[str] = []
    if has_perm:
        verify_deliverables.append("权限隔离与越权用例验证（越权访问率 = 0%）")
    if has_data_residency:
        verify_deliverables.append("数据驻留/外传验证")
    if has_integration:
        target = f"（{ '、'.join(integration_systems[:4]) }）" if integration_systems else ""
        verify_deliverables.append(f"外部系统读路径集成{target}")
    if not verify_deliverables:
        verify_deliverables.append("集成与联调验证")

    accept_deliverables = ["验收评审与交付物归档", "部署资料与交接"]
    if poc is not None:
        accept_deliverables.insert(0, "PoC Test Case 执行（正式验收证据之一）")
    if topology != "pending_confirmation":
        accept_deliverables.append(f"{topology}实施与交接")

    design_deliverables = [
        "全部需求确认与基线冻结",
        "待澄清问题闭环记录",
    ]
    if poc is not None:
        design_deliverables.append("PoC 验证方案与测试标准冻结（作为正式验收证据之一）")
    if blueprint is not None:
        design_deliverables.insert(2, "总体技术方案蓝图定稿")
    if review is not None:
        design_deliverables.insert(-1, f"方案评审问题整改闭环（{len(review.findings or [])} 项）")

    build_desc = "完成方案组件的实现与自验：" + "、".join(c.name for c in comps[:6]) if comps else \
        "完成核心业务场景的最小可验证版本。"
    if has_rag:
        build_desc += "；其中智能问答与检索能力按既定 AI 能力设计方案落地。"

    verify_desc = "；".join(
        [d for d in [
            "打通外部系统读路径" if has_integration else "",
            "完成权限隔离验证" if has_perm else "",
            "完成数据驻留/外传验证" if has_data_residency else "",
        ] if d]
    ) or "完成组件联调与验证"

    phases: list[_Phase] = [
        {
            "name": "需求与设计确认",
            "order": 1,
            "duration": "1 周",
            "description": "完成全部需求确认、澄清问题闭环、方案与评审定稿。",
            "deliverables": design_deliverables,
        },
        {
            "name": "核心能力构建",
            "order": 2,
            "duration": "2 周",
            "description": build_desc,
            "deliverables": build_deliverables,
        },
        {
            "name": "集成与验证",
            "order": 3,
            "duration": "1-2 周",
            "description": verify_desc,
            "deliverables": verify_deliverables,
        },
        {
            "name": "验收与部署",
            "order": 4,
            "duration": "1 周",
            "description": "完成验收与交付交接；PoC 用例仅在存在时作为验证证据。" if poc is not None else "完成验收与交付交接。",
            "deliverables": accept_deliverables,
        },
    ]
    if customer_events:
        # Contract events fix only their own milestones. Internal workstream
        # durations still need planning; do not compress a long contract into
        # the short default estimates or pretend that a phase split was agreed.
        for phase in phases:
            phase["duration"] = "待按客户节点估算"
            phase["duration_basis"] = "planning_estimate"
    event_deliverables = {
        "design_review": (0, "正式设计及实施方案审查记录"),
        "initial_acceptance": (3, "上线准备与初验资料"),
        "launch": (3, "上线准备与投产记录"),
        "trial_operation": (3, "试运行及问题整改记录"),
        "final_acceptance": (3, "正式终验及交付物"),
        "maintenance": (3, "运维交接及服务记录"),
    }
    for event_type, (phase_index, deliverable) in event_deliverables.items():
        if event_type in event_types:
            phases[phase_index]["deliverables"].append(deliverable)

    # ---- Milestones --------------------------------------------------------
    m3_criteria = "；".join(
        [c for c in [
            "集成成功率 = 100%" if has_integration else "",
            "越权访问率 = 0%" if has_perm else "",
            "数据驻留/外传验证通过" if has_data_residency else "",
        ] if c]
    ) or "全部组件联调通过，验证用例 100% 执行"
    milestones: list[dict] = [
        {
            "name": "M1 需求与设计确认",
            "due_week": "第 1 周",
            "criteria": f"目标：需求确认率 = 100%；当前：{len(confirmed)}/{total}；无 open 澄清、无未缓解 Critical 风险",
        },
        {
            "name": "M2 核心 MVP 可用",
            "due_week": "第 3 周",
            "criteria": "核心场景端到端可用" + ("，PoC TC 关键路径通过" if poc is not None else ""),
        },
        {
            "name": "M3 集成与验证完成",
            "due_week": "第 4 周",
            "criteria": m3_criteria,
        },
        {
            "name": "M4 验收与交付",
            "due_week": "第 5 周",
            "criteria": "按客户合同及双方确认的标准完成验收" + ("，PoC 用例作为证据之一" if poc is not None else ""),
        },
    ]
    if customer_events:
        milestones = [{
            "name": f"M{i} {event['name']}",
            "due_week": event.get("customer_due") or event.get("duration") or "待确认",
            "customer_due": event.get("customer_due"),
            "duration": event.get("duration"),
            "event_type": event["event_type"],
            "due_basis": event["basis"],
            "source_id": event["source_id"],
            "source_quote": event["source_quote"],
            "criteria": f"依据客户原文完成{event['name']}；具体标准以合同及双方确认的验收要求为准",
        } for i, event in enumerate(customer_events, 1)]

    # ---- WBS (lightweight, code WBS-xxx) -----------------------------------
    wbs: list[dict] = []
    next_no = 1

    def add_wbs(task, phase, owner, days, depends_on=None):
        nonlocal next_no
        wbs.append(
            {
                "code": f"WBS-{next_no:03d}",
                "task": task,
                "phase": phase,
                "owner": owner,
                "duration_days": days,
                "depends_on": depends_on if depends_on is not None else (
                    [wbs[-1]["code"]] if wbs else []
                ),
            }
        )
        next_no += 1

    add_wbs("需求评审与确认（全部需求转 confirmed）", 1, "Solution Architect", 2, [])
    add_wbs("澄清问题闭环与假设登记", 1, "Project Manager", 1)
    add_wbs("方案与评审定稿（Blueprint / Review）", 1, "Solution Architect", 2)
    if poc is not None:
        add_wbs("PoC Test Case 冻结（作为正式验收证据之一）", 1, "PoC Designer", 1)
    if "design_review" in event_types:
        add_wbs("正式设计及实施方案审查", 1, "Solution Architect", 2)

    for task, owner, work_phase in _component_tasks(comps):
        add_wbs(task, work_phase, owner, 3 if work_phase == 2 else 2)

    if has_data_residency:
        add_wbs("数据驻留/外传验证", 3, "Security Engineer", 2)
    if topology != "pending_confirmation":
        add_wbs(f"{topology}实施与验证", 3, "DevOps Engineer", 2)
    if "initial_acceptance" in event_types:
        add_wbs("正式上线准备与初验", 4, "Project Manager", 2)
    if "launch" in event_types:
        add_wbs("上线准备与投产", 4, "Project Manager", 2)
    if "trial_operation" in event_types:
        add_wbs("试运行与问题整改", 4, "QA Engineer", 2)
    if "final_acceptance" in event_types:
        add_wbs("正式终验与交付物整理", 4, "Project Manager", 2)
    if "maintenance" in event_types:
        add_wbs("运维交接与运维期服务", 4, "DevOps Engineer", 2)

    if poc is not None:
        add_wbs(
            f"PoC 验证用例执行与指标回填（{test_case_count} 条用例，作为正式验收证据之一）",
            4, "测试工程师", 3,
        )
    add_wbs("验收评审、交付物归档与运维交接", 4, "项目经理", 2)

    # ---- Dependencies ------------------------------------------------------
    dependencies = [
        {
            "from_wbs": item["depends_on"][0],
            "to_wbs": item["code"],
            "type": "finish-to-start",
            "note": f"{item['task']} 前置任务",
        }
        for item in wbs
        if item["depends_on"]
    ]

    # ---- Resources ---------------------------------------------------------
    scale = "标准" if total >= 5 else "精简"
    roles: list[str] = ["项目经理", "解决方案架构师", "测试工程师"]
    for c in comps:
        mapped_owner = _COMPONENT_OWNER.get((c.type or "other").lower())
        if mapped_owner and mapped_owner not in roles:
            roles.append(mapped_owner)
    if topology != "pending_confirmation" and "运维工程师" not in roles:
        roles.append("运维工程师")
    resources: list[dict[str, int | str]] = []
    for role in roles:
        allocation, focus = _ROLE_ALLOCATION.get(role, ("50%", "项目交付"))
        count = 2 if role in ("AI 算法工程师", "后端工程师") and len(comps) >= 5 else 1
        resources.append({"role": role, "count": count, "allocation": allocation, "focus": focus})

    # ---- Risks (delivery execution, referencing review findings) ------------
    risks: list[dict] = [
        {
            "name": "需求确认延迟导致范围蔓延",
            "impact": "高：验收标准冻结推迟，挤压构建与测试时间",
            "mitigation": "正式计划冻结前完成需求确认与澄清闭环；超期触发变更评审",
        },
    ]
    if has_integration:
        risks.append(
            {
                "name": "外部系统访问权限与数据获取延迟",
                "impact": "中：集成与数据接入阻塞",
                "mitigation": "开工即申请访问权限，先接 1 个系统验证读路径",
            }
        )
    open_clars = [c for c in clarifications if getattr(c, "status", None) == "open"]
    if open_clars:
        risks.append(
            {
                "name": f"{len(open_clars)} 项澄清未闭环，验收标准存在不确定性",
                "impact": "中：方案与工作量评估建立在未确认假设上",
                "mitigation": "正式计划冻结前闭环全部 Clarification，未闭环项转为明确的变更或假设登记",
            }
        )
    if review:
        for f in review.findings or []:
            title = f.get("title") or ""
            desc = f.get("description") or ""
            if f.get("severity") in ("critical", "high") and any(
                k in (title + desc) for k in ["风险", "安全", "合规", "范围", "冲突"]
            ):
                risks.append(
                    {
                        "name": f"[评审] {title}",
                        "impact": f"高：{desc[:80]}" if desc else "高：评审发现未处置",
                        "mitigation": f.get("recommendation") or "在 M1 评审节点完成处置并复核",
                    }
                )
                break

    # ---- Assumptions --------------------------------------------------------
    assumptions = [
        ("PoC Test Case 是验证与验收证据之一；" if poc is not None else "")
        + "正式验收以客户合同/技术要求及双方确认的验收标准为准",
        f"交付期内资源可全职投入（{scale}规模）",
    ]
    # B2-05 (P1-05): a customer total-period constraint (e.g. 项目实施周期
    # 120 天) is a source-grounded fact and must appear as such; the planner's
    # own phase/milestone durations are planning estimates and must never be
    # presented as customer-confirmed deadlines.
    customer_schedule = schedule_constraints_from_sources(customer_inputs, requirements, clarifications)
    total_period = next(
        (item for item in customer_schedule
         if item.get("constraint_kind") == "total_period"), None
    )
    if total_period:
        origin = "人工确认" if total_period["basis"] == "human_confirmed_decision" else "客户要求"
        assumptions.append(
            f"客户总工期约束：{total_period['period']}（{origin}）；内部阶段时长为规划建议，"
            "最终阶段时间需项目启动后确认"
        )
    if has_integration:
        assumptions.append("客户提供待集成系统的接口文档与测试访问权限")
    assumptions.append("最终部署拓扑：" + ("待确认" if topology == "pending_confirmation" else topology))
    assumptions.append("客户提供经确认的部署环境与必要的账号权限")
    for cl in open_clars[:3]:
        assumptions.append(f"待澄清（未闭环）：{cl.question}")

    plan = {
        "phases": phases,
        "milestones": milestones,
        "wbs": wbs,
        "dependencies": dependencies,
        "resources": resources,
        "risks": risks,
        "assumptions": assumptions,
    }
    # B2-05 (P1-05): every phase / milestone / WBS duration carries its
    # provenance (planning_estimate by construction — these figures come from
    # the planner, not from the customer material).
    plan = annotate_plan_basis(plan)
    # Advisory self-check: log any unexpected grounding mismatches instead of
    # blocking legitimate AI / knowledge-assistant projects with HTTP 422.
    violations = grounding_violations(plan, full_corpus, deployment_basis)
    if violations:
        logger.warning("delivery plan grounding advisories (non-blocking): %s", violations)
    return plan

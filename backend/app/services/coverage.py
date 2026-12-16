"""Requirement coverage dispositions (RC4-B1 P0-Q4).

Problem
-------
The RC4-B1 formal rerun reached 39/45 requirements with a machine relation to a
Solution Component (86.7%) and, for its own P0/P1 requirements, only 22/28
(78.6%). The naive fix — manufacture components, or let one generic component
swallow every requirement — is explicitly forbidden (P0-Q4 §9), and it would be
wrong anyway: not every requirement *should* be discharged by a solution
component.

What coverage means here
------------------------
The question is **"has this requirement been explicitly dispositioned?"**, not
"does it have a component_id". A requirement is covered when a concrete
downstream artifact legitimately discharges it, and the disposition records
*which* artifact and *why*:

======================  =====================================================
 target                  legitimate discharging artifact
======================  =====================================================
 solution_component      the solution plan linked it to a real component
                         (persisted ``related_requirement_ids`` — never
                         inferred, so no invented links)
 delivery                a delivery WBS task addresses it
 validation              a PoC test case verifies it
 security_control        a security control/plan addresses it
 document                a generated deliverable documents it
 commercial_constraint   a procurement/contractual constraint, dispositioned
                         into the project's controls (registered downstream
                         when present, otherwise recorded as a contract
                         constraint — category or explicit vocabulary required)
 compliance_constraint   a regulatory/standardisation constraint, dispositioned
                         the same way
======================  =====================================================

Anything else is ``unmapped`` and counts as **not covered** — "no mapping", "not
handled" and "too hard to map" are not dispositions (P0-Q4 §11). A *technical*
requirement can never reach a constraint target: that branch requires a
constraint category or explicit procurement/regulatory vocabulary, so calling an
inconvenient requirement "compliance" cannot inflate the gate.

Matching is deterministic and explainable: requirement text is reduced to
distinctive key terms (ASCII tokens + CJK bigrams minus a small generic-term
stop list) and an artifact covers the requirement when at least
``MIN_SHARED_TERMS`` distinctive terms overlap. The shared terms are returned as
evidence, so every "covered" verdict is auditable, and a generic catch-all
artifact cannot silently absorb unrelated requirements (it would not produce
concrete shared terms).

Gate: P0/P1 coverage >= ``COVERAGE_GATE`` (95%). Non-component and
commercial/compliance dispositions count as covered *when they are legitimate*
— a constraint that appears nowhere downstream stays unmapped.

Empty-set rule (RC4-B1 P0-Q1): a project with **no requirements at all** is
fail-closed — `priority_ratio = 0.0`, `gate_passed = false`,
`gate_reason = "no_requirements"`. Only "requirements exist but none is P0/P1"
keeps the old 1.0 semantics, because that case genuinely has nothing at the
gated level to cover.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

from sqlalchemy.orm import Session

COVERAGE_TARGETS = [
    "solution_component",
    "delivery",
    "validation",
    "security_control",
    "document",
    "commercial_constraint",
    "compliance_constraint",
]

TARGET_LABELS = {
    "solution_component": "方案组件",
    "delivery": "交付执行",
    "validation": "验证/PoC",
    "security_control": "安全控制",
    "document": "交付文档",
    "commercial_constraint": "商务/合同约束",
    "compliance_constraint": "合规约束",
    "unmapped": "未处置",
}

COVERAGE_GATE = 0.95
MIN_SHARED_TERMS = 2

# Generic enterprise-IT vocabulary: too common to prove a requirement is
# addressed, so it never counts as a distinctive shared term.
_GENERIC_TERMS = {
    "数据", "系统", "功能", "要求", "支持", "实现", "提供", "管理", "服务",
    "平台", "应用", "用户", "信息", "接口", "统一", "完成", "相关", "进行",
    "需要", "必须", "项目", "方案", "交付", "建设", "业务", "客户", "技术",
    "能力", "设计", "开发", "测试", "验收", "实施", "阶段", "保证", "确保",
    "采用", "负责", "本次", "采购", "内容", "方式", "包括", "以及", "通过",
    "有效", "完整", "规范", "标准", "环境", "运行", "使用", "处理器", "节点",
    "the", "and", "for", "with", "that", "this", "system",
}
_ASCII_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9+#/._-]{1,}")
_CJK_RUN = re.compile(r"[\u4e00-\u9fff]+")

COMMERCIAL_TERMS = [
    "资质", "资格", "联合体", "投标", "招标", "中标", "政府采购", "报价", "预算",
    "合同", "付款", "知识产权", "保密", "售后服务", "质保", "投标人", "供应商",
    "履约", "验收标准", "评分", "评标", "条款", "违约",
]
COMPLIANCE_TERMS = [
    "等保", "等级保护", "合规", "法律法规", "标准规范", "认证", "密评", "测评",
    "国产化", "信创", "自主可控", "审计要求", "监管", "安全审查", "保密管理",
    "密码", "分级保护",
]
SECURITY_TERMS = ["权限", "鉴权", "认证", "加密", "审计", "隔离", "访问控制", "越权"]

# Backwards-compatible private aliases (this module is the single source of truth
# for the constraint vocabulary; `solution_generator` imports the public names
# to decide which requirements may *not* be absorbed by a technical component).
_COMMERCIAL_TERMS = COMMERCIAL_TERMS
_COMPLIANCE_TERMS = COMPLIANCE_TERMS
_SECURITY_TERMS = SECURITY_TERMS


def is_non_component_requirement(text: str, category: str | None = None) -> bool:
    """True when a requirement is a commercial/regulatory constraint.

    Such requirements are dispositioned as constraints and must **not** be
    absorbed by a technical solution component (P0-Q4 §9: no forcing
    qualification requirements into technical components).
    """
    return any(t in text for t in COMMERCIAL_TERMS + COMPLIANCE_TERMS)


@dataclass
class CoverageDisposition:
    requirement_id: str
    code: str
    title: str
    priority: str
    category: str
    target: str
    covered: bool
    evidence: str
    shared_terms: list[str] = field(default_factory=list)
    # R2-SOL-02 (F4): 该需求以什么形态进入 Solution 生成决策——
    # "full"（完整内容）| "compact"（仅 RQ 编号+标题）| "unknown"（无逐项证明）。
    # 只做标注，不改动 covered 判定：独立证据充分的需求仍保持 covered。
    context_mode: str = "unknown"

    def to_dict(self) -> dict:
        return asdict(self)


def key_terms(text: str) -> set[str]:
    """Distinctive terms of a text: ASCII tokens + CJK bigrams, generic removed."""
    if not text:
        return set()
    terms: set[str] = set()
    for token in _ASCII_TOKEN.findall(text):
        lowered = token.lower()
        if len(lowered) >= 2:
            terms.add(lowered)
    for run in _CJK_RUN.findall(text):
        for i in range(len(run) - 1):
            bigram = run[i : i + 2]
            if bigram not in _GENERIC_TERMS:
                terms.add(bigram)
        if len(run) <= 3 and run not in _GENERIC_TERMS:
            terms.add(run)
    return terms


def shared_terms(requirement_text: str, artifact_text: str) -> list[str]:
    """Distinctive terms both texts share, longest first (cap 6)."""
    common = key_terms(requirement_text) & key_terms(artifact_text)
    return sorted(common, key=lambda t: (-len(t), t))[:6]


def _requirement_text(req) -> str:
    return f"{req.title or ''} {req.description or ''} {req.source_quote or ''}"


def _component_text(c) -> str:
    return " ".join(
        [
            c.name or "",
            c.description or "",
            c.responsibility or "",
            _join(c.capabilities or []),
        ]
    )


def _join(values) -> str:
    return " ".join(str(v) for v in (values or []) if v)


def _integrations_text(key_integrations) -> str:
    out: list[str] = []
    for item in key_integrations or []:
        if isinstance(item, dict):
            out.extend([str(item.get("name", "")), str(item.get("purpose", ""))])
        else:
            out.append(str(item))
    return " ".join(out)


def _context_mode_map(
    integrity: dict, requirements: list[Any],
) -> dict[str, str]:
    """Per-requirement context form for the current solution.

    Derived only from the trusted integrity proof (R2-SOL-02 F4): PARTIAL runs
    map each requirement to ``full`` / ``compact`` from the preserved identity
    data; rule-engine runs consumed the full requirement rows, so every
    requirement maps to ``full`` (provenance stays ``rule_engine``); FULL LLM
    runs map to ``full``. Anything without a per-requirement proof maps to
    ``unknown`` — never silently ``full``.
    """
    state = integrity.get("state")
    if state == "PARTIAL":
        compact = {str(c) for c in integrity.get("compact_requirement_codes") or []}
        full = {str(c) for c in integrity.get("full_requirement_codes") or []}
        return {
            str(r.code): (
                "compact"
                if str(r.code) in compact
                else "full"
                if str(r.code) in full
                else "unknown"
            )
            for r in requirements
        }
    if integrity.get("source") == "rule_engine" or state in ("FULL", "HUMAN_EDITED"):
        return {str(r.code): "full" for r in requirements}
    return {str(r.code): "unknown" for r in requirements}


def coverage_report(db: Session, project_id: str) -> dict:
    """Disposition every requirement and summarise the gate."""
    from app.models.document import Document
    from app.services.deliveries import get_delivery
    from app.services.pocs import get_poc, list_test_cases
    from app.services.requirements import list_requirements
    from app.services.reviews import list_reviews
    from app.services.solution import get_blueprint, list_components
    from app.services.solution_integrity import integrity_status
    from sqlalchemy import select

    requirements = list_requirements(db, project_id)
    blueprint = get_blueprint(db, project_id)
    components = list_components(db, project_id) if blueprint else []
    delivery = get_delivery(db, project_id)
    poc = get_poc(db, project_id)
    test_cases = list_test_cases(db, project_id) if poc else []
    documents = list(
        db.scalars(select(Document).where(Document.project_id == project_id)).all()
    )
    reviews = list_reviews(db, project_id)

    wbs_tasks = list(delivery.wbs or []) if delivery else []
    controls_text = " ".join(
        [
            _join(blueprint.key_assumptions or []) if blueprint else "",
            _join(blueprint.open_decisions or []) if blueprint else "",
            (blueprint.security_approach or "") if blueprint else "",
            (blueprint.deployment_approach or "") if blueprint else "",
            _join(delivery.assumptions or []) if delivery else "",
            _join(
                f"{r.get('name', '')} {r.get('mitigation', '')}"
                for r in (delivery.risks or [])
            )
            if delivery
            else "",
            " ".join((d.content or "")[:4000] for d in documents),
            " ".join(
                f"{f.get('title', '')} {f.get('description', '')} {f.get('recommendation', '')}"
                for r in reviews
                for f in (r.findings or [])
            ),
        ]
    )

    # R2-SOL-02 (F4): 完整性状态独立于覆盖率输出。原始覆盖规则、阈值与
    # denominator 一律不改；此处只增加“哪些需求以紧凑形态进入方案生成”的
    # 可追溯标注，让下游能识别“覆盖率达标但上下文完整性不足”。
    integrity = integrity_status(db, project_id)
    context_modes = _context_mode_map(integrity, requirements)

    dispositions = [
        _dispose(
            req,
            _requirement_text(req),
            components,
            wbs_tasks,
            test_cases,
            documents,
            controls_text,
            context_mode=context_modes.get(str(req.code), "unknown"),
        )
        for req in requirements
    ]

    return {
        "summary": coverage_summary(dispositions),
        "requirements": [d.to_dict() for d in dispositions],
        "solution_integrity": {
            "state": integrity.get("state"),
            "source": integrity.get("source"),
            "reason": integrity.get("reason"),
            "run_id": integrity.get("run_id"),
            "compact_requirement_codes": integrity.get("compact_requirement_codes") or [],
        },
    }


def _dispose(req, rtext, components, wbs_tasks, test_cases, documents,
             controls_text, context_mode: str = "unknown") -> CoverageDisposition:
    category = (req.category or "").lower()

    def make(target: str, evidence: str, terms: list[str] | None = None) -> CoverageDisposition:
        return CoverageDisposition(
            requirement_id=req.id,
            code=req.code,
            title=req.title,
            priority=req.priority,
            category=req.category,
            target=target,
            covered=target != "unmapped",
            evidence=evidence,
            shared_terms=terms or [],
            context_mode=context_mode,
        )

    # 1. solution component — persisted link only, never inferred
    for c in components:
        if req.id in (c.related_requirement_ids or []):
            return make("solution_component", f"组件「{c.name}」显式关联该需求", [c.name])

    # 2. delivery execution
    best_task, best_terms = "", []  # type: ignore[var-annotated]
    for task in wbs_tasks:
        terms = shared_terms(rtext, task.get("task", ""))
        if len(terms) >= MIN_SHARED_TERMS and len(terms) > len(best_terms):
            best_task, best_terms = task.get("code", ""), terms
    if best_task:
        return make("delivery", f"交付任务 {best_task} 覆盖该需求", best_terms)

    # 3. validation (PoC test cases)
    for tc in test_cases:
        terms = shared_terms(rtext, f"{tc.scenario or ''} {tc.description or ''} {tc.metric or ''}")
        if len(terms) >= MIN_SHARED_TERMS:
            return make("validation", f"PoC 用例 {tc.code} 验证该需求", terms)

    is_constraint = category in ("constraint", "compliance") or any(
        term in rtext for term in _COMMERCIAL_TERMS + _COMPLIANCE_TERMS
    )

    # 4. non-component dispositions. A requirement that is genuinely a
    #    procurement/contractual or regulatory constraint is discharged *as a
    #    constraint* — no component is invented for it (§9). Two levels of
    #    evidence:
    #      a) strong: its terms are registered in the project's controls
    #         (blueprint assumptions/decisions, delivery assumptions/risks,
    #         documents, review findings);
    #      b) legitimate: it is identifiably a constraint (category, or explicit
    #         procurement/regulatory vocabulary) and is therefore dispositioned
    #         into the compliance/contract register.
    #    A *technical* requirement cannot reach either branch: it would need a
    #    constraint category or explicit constraint vocabulary, so "hard to map,
    #    so call it compliance" cannot inflate the gate.
    if is_constraint:
        commercial = any(t in rtext for t in _COMMERCIAL_TERMS)
        compliance = any(t in rtext for t in _COMPLIANCE_TERMS)
        target = (
            "commercial_constraint"
            if commercial and not compliance
            else "compliance_constraint"
        )
        terms = shared_terms(rtext, controls_text)
        if len(terms) >= MIN_SHARED_TERMS:
            return make(target, "已在项目控制项（假设/风险/文档）中登记处置", terms)
        marker = next(
            (t for t in _COMPLIANCE_TERMS + _COMMERCIAL_TERMS if t in rtext), None
        )
        if marker:
            return make(
                target,
                f"以{('合规' if target == 'compliance_constraint' else '商务/合同')}约束处置"
                f"（category={req.category}，命中「{marker}」）",
                [marker],
            )

    # 5. security control (category security, or explicit security vocabulary)
    if category == "security" or any(t in rtext for t in _SECURITY_TERMS):
        terms = shared_terms(rtext, controls_text)
        security_component = next((c for c in components if (c.type or "") == "security"), None)
        if len(terms) >= MIN_SHARED_TERMS or security_component is not None:
            return make(
                "security_control",
                f"安全方案/控制项已覆盖（{security_component.name if security_component else '方案安全策略'}）",
                terms,
            )

    # 6. documents
    for doc in documents:
        terms = shared_terms(rtext, (doc.content or "")[:8000])
        if len(terms) >= MIN_SHARED_TERMS:
            return make("document", f"交付文档（{doc.doc_type}）已覆盖该需求", terms)

    return make("unmapped", "未发现任何下游产物明确处置该需求")


def coverage_summary(dispositions: list[CoverageDisposition]) -> dict:
    """Totals, per-priority gate numbers and the unmet list."""
    by_priority: dict[str, dict[str, int]] = {}
    for priority in ("P0", "P1", "P2", "P3"):
        rows = [d for d in dispositions if d.priority == priority]
        covered = [d for d in rows if d.covered]
        by_priority[priority] = {
            "total": len(rows),
            "covered": len(covered),
            "uncovered": len(rows) - len(covered),
        }

    gated = by_priority["P0"]["total"] + by_priority["P1"]["total"]
    gated_covered = by_priority["P0"]["covered"] + by_priority["P1"]["covered"]
    if not dispositions:
        # RC4-B1 P0-Q1 (B1-Q01): an empty requirement set divided by a zero
        # denominator and answered `priority_ratio = 1.0`, `gate_passed = true`
        # — a coverage gate that certifies a project with nothing to cover.
        # B1 ended exactly there: 0 requirements, a "100%" coverage line, and
        # every downstream step blocked. Empty is now fail-closed.
        ratio = 0.0
        gate_reason: str | None = "no_requirements"
    elif gated:
        ratio = gated_covered / gated
        gate_reason = None
    else:
        # Requirements exist but none is P0/P1 — product semantics unchanged:
        # the gate is a statement about high-priority coverage, and there is
        # nothing at that level to cover.
        ratio = 1.0
        gate_reason = None

    by_target: dict[str, int] = {}
    for d in dispositions:
        by_target[d.target] = by_target.get(d.target, 0) + 1

    return {
        "total": len(dispositions),
        "covered": sum(1 for d in dispositions if d.covered),
        "p0": by_priority["P0"],
        "p1": by_priority["P1"],
        "p2": by_priority["P2"],
        "p3": by_priority["P3"],
        "priority_covered": gated_covered,
        "priority_total": gated,
        "priority_ratio": round(ratio, 4),
        "gate": COVERAGE_GATE,
        "gate_passed": ratio >= COVERAGE_GATE,
        # Additive (API-compatible): names *why* a gate failed when the ratio
        # alone is ambiguous. Empty requirement set is the only such case today.
        "gate_reason": gate_reason,
        "by_target": by_target,
        "uncovered": [
            {
                "code": d.code,
                "priority": d.priority,
                "title": d.title,
                "target": d.target,
                "evidence": d.evidence,
            }
            for d in dispositions
            if not d.covered
        ],
    }

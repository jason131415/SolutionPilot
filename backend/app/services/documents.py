"""Document Center service (spec §11.3).

D01-D04 (2026-09-09): the LLM context now carries the full structured fact
snapshot (requirement descriptions & source quotes, complete findings and test
cases, human-confirmed blueprint decisions, full WBS), documents are persisted
with a deterministic source fingerprint and a minimal fact-coverage check, and
export renders real tables/headings instead of verbatim Markdown.
"""
import re
from copy import deepcopy
import hashlib
import json
import logging
import zipfile
from datetime import date, datetime, timezone
from io import BytesIO
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agents.base_agent import estimate_tokens
from app.agents.document_agent import DocumentAgent
from app.models.ai_design import AIDesign
from app.models.document import DOCUMENT_TYPE_LABELS, DOCUMENT_TYPES, Document
from app.models.project import Project
from app.schemas.document import DocumentGenerate, validate_doc_type
from app.services import document_generator as generator
from app.services.document_state import DocumentFactSnapshot, check_document_state_consistency
from app.services.clarifications import list_clarifications
from app.services.deliveries import get_delivery
from app.services.delivery_basis import (
    DEPLOYMENT_DOC_TYPES, build_delivery_basis, deployment_grounding_violations,
    inject_delivery_basis, render_deployment_basis_section,
)
from app.services.inputs import list_inputs
from app.services.integration_scope import integration_scope_lines
from app.services.pocs import get_poc, list_test_cases
from app.services.requirements import list_requirements
from app.services.reviews import list_reviews
from app.services.risks import list_risks
from app.services.solution import get_blueprint, list_components
from app.services.tender_response import (
    TenderResponseIndex,
    build_tender_response_index,
    inject_tender_response,
)



from app.services.documents_export import (
    _export_docx,
    _export_pdf,
    _export_pptx,
    _inject_export_status_block,
    parse_md_blocks,  # noqa: F401  (re-export, see below)
    render_export_status_md,
)
from app.services.documents_quality import (
    NARRATIVE_DOC_TYPES,
    _quality_check,  # noqa: F401  (re-export, see below)
    _quality_check_detailed,
)
# Re-exports for backward compatibility (Sprint 35B split)
from app.services.documents_export import (  # noqa: F401
    _strip_md,
    _strip_heading_number,
    _cover_meta,
    _collect_toc,
    _toc_numbered,
    _HeadingNumberer,
    _brand_color,
    _tint,
    _revision_rows,
    _running_header_text,
    _set_run_font,
    _add_page_number,
    _add_bookmark,
    _shade_cell,
    _shade_paragraph,
    _add_docx_toc,
    _setup_docx_styles,
    _pdf_safe,
    _table_widths,
    _register_pdf_cn_font,
    _split_para,
    _parse_table,
)
from app.services.documents_quality import (  # noqa: F401
    _extract_metrics,
    _parse_target,
    _classify_metric,
    _check_test_case_target,
    _source_periods,
    _trace_cats,
    _check_traceability,
    _check_unsourced_periods,
    _check_requirement_metrics,
    _norm,
    _fuzzy_in,
    _fragment_hits,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Customer-input context policy (RC4-B1 P0-3 / B1-Q02)
# ---------------------------------------------------------------------------
# `content[:4000]` was a silent, head-only cut. The B1 procurement body is 4605
# chars, so the fixed constant landed *inside* clause 2.6 and the tail — the
# third-party functional/performance testing requirement, the formal test
# report, team >= 5 people, PM > 10 years, the PM certificate and the final
# deliverables list — never reached any of the 8 Document Agents at all. The
# Requirement Agent had already failed on that same material, so the fixed
# constant meant the evidence was dropped twice.
#
# Policy: no fixed character constant may silently drop the tail of a customer
# input.
#   * fits the allowance -> the whole text goes in, no marker (nothing was cut);
#   * does not fit       -> head + tail around an explicit marker, so the model
#                           is told it holds an excerpt and still sees the end
#                           of the material (which is where acceptance-relevant
#                           clauses live).
# Token-aware, not character-count-aware: a Chinese character costs ~1 token
# while ~4 ASCII characters cost one, so a character constant is the wrong unit
# for both the budget and the cutoff.
DOC_INPUT_MAX_TOKENS = 8000


def _fits_tokens(text: str, max_tokens: int) -> bool:
    return estimate_tokens(text) <= max_tokens


def _prefix_within_tokens(text: str, max_tokens: int) -> str:
    """Longest prefix of `text` within `max_tokens` (binary search)."""
    if max_tokens <= 0:
        return ""
    if _fits_tokens(text, max_tokens):
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _fits_tokens(text[:mid], max_tokens):
            lo = mid
        else:
            hi = mid - 1
    return text[:lo]


def _suffix_within_tokens(text: str, max_tokens: int) -> str:
    """Longest suffix of `text` within `max_tokens` (binary search)."""
    if max_tokens <= 0:
        return ""
    if _fits_tokens(text, max_tokens):
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _fits_tokens(text[len(text) - mid :], max_tokens):
            lo = mid
        else:
            hi = mid - 1
    return text[len(text) - lo :]


def customer_input_for_context(content: str, max_tokens: int = DOC_INPUT_MAX_TOKENS) -> str:
    """Customer input as it enters a Document Agent's context.

    Deterministic in the text alone: the same input always compacts to the same
    string. The fingerprint covers full input text because integration-support
    rendering can also inspect source clauses outside this LLM excerpt.
    """
    if not content:
        return ""
    if _fits_tokens(content, max_tokens):
        return content
    marker = (
        f"\n\n[注：该客户输入过长，此处为节选（原文 {len(content)} 字符）。"
        f"已保留开头与结尾，中间部分被省略；请仅以已给出的内容为准，"
        f"不得假定被省略的内容不存在。]\n\n"
    )
    room = max(2, max_tokens - estimate_tokens(marker))
    head_room = room * 2 // 3
    tail_room = room - head_room
    return (
        f"{_prefix_within_tokens(content, head_room)}"
        f"{marker}"
        f"{_suffix_within_tokens(content, tail_room)}"
    )


def get_document(db: Session, doc_id: str) -> Document:
    doc = db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


def list_documents(db: Session, project_id: str) -> list[Document]:
    return list(
        db.scalars(
            select(Document)
            .where(Document.project_id == project_id)
            .order_by(Document.created_at.desc())
        ).all()
    )


def _extract_title(content: str, fallback: str) -> str:
    """First line is the Markdown H1 heading authored by the LLM."""
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            return stripped.lstrip("#").strip() or fallback
        if stripped:
            break
    return fallback


_STAGE_LABELS: dict[str, str] = {
    "discovery": "需求调研",
    "design": "方案设计",
    "review": "方案评审",
    "poc": "概念验证",
    "delivery": "交付实施",
    "closed": "已结项",
}

_TC_STATUS_LABELS: dict[str, str] = {
    "pending": "待执行",
    "running": "执行中",
    "passed": "已通过",
    "failed": "未通过",
    "blocked": "受阻",
}

_TARGET_BASIS_LABELS: dict[str, str] = {
    "functional_acceptance": "功能验收",
    "customer_constraint": "客户明确指标",
    "requirement_statement": "需求基线",
    "recommended_baseline": "推荐量化基线",
}


def _req_line(r) -> str:
    status_cn = {"proposed": "待确认", "confirmed": "已确认", "rejected": "已拒绝"}.get(
        str(getattr(r, "status", "") or ""), str(getattr(r, "status", "") or "待确认")
    )
    line = (
        f"- {r.code} [{r.category}/{r.priority}] {r.title}"
        f"（状态：{status_cn}）"
    )
    confidence = getattr(r, "confidence", None)
    line += f"\n  置信度：{confidence if confidence is not None else '—'}"
    if r.description:
        line += f"\n  描述：{r.description}"
    if r.source_quote:
        line += f"\n  来源引用：{r.source_quote}"
    if r.status == "rejected":
        line += "\n  【已明确拒绝】不得写入交付范围或验收承诺。"
    if r.status == "confirmed":
        line += "\n  【已确认】以上指标与原文为准，禁止改写或替换。"
    return line


def _blueprint_lines(
    bp, valid_requirement_ids=None, requirements=None, customer_inputs=None
) -> list[str]:
    lines: list[str] = []
    if not bp:
        return lines
    lines.append(f"- 业务目标：{bp.business_goal or '—'}")
    if bp.solution_overview:
        from app.services.solution_semantics import MARKER, disposition_narrative, read_dispositions
        overview = bp.solution_overview.split(MARKER)[0].strip()
        lines.append(f"- 方案总览（人工定稿）：{overview}")
        landing = disposition_narrative(read_dispositions(bp.solution_overview), requirements or [])
        if landing:
            lines.append("- 已保存非组件义务承接：\n" + landing)
    if bp.design_principles:
        lines.append(f"- 设计原则：{'; '.join(str(x) for x in bp.design_principles)}")
    if bp.key_integrations:
        # RC4-B1 C1/C2 (§9): the document context must never present every
        # blueprint integration as this project's delivery commitment. Each
        # entry carries its scope label, and the note states which one counts
        # as delivered scope — an `existing_context` system is background, a
        # `pending_confirmation` one is still awaiting the customer.
        # Independent review follow-ups (L2 context fidelity + semantic
        # authorization + authorization trust boundary): forward the project's
        # requirement objects and CustomerInputs so genuinely authorized
        # delivery_scope integrations keep their real UUIDs (None stays
        # "未校验", never "无"), while an unrelated UUID — or one whose only
        # apparent support was the item's own purpose — is never displayed.
        lines.append("- 关键集成（按 scope 区分；只有「本期交付集成」属于当前交付范围）：")
        lines.extend(
            f"  - {item}"
            for item in integration_scope_lines(
                bp.key_integrations, valid_requirement_ids, requirements, customer_inputs
            )
        )
    if bp.security_approach:
        lines.append(f"- 安全方案（人工确认）：{bp.security_approach}")
    if bp.deployment_approach:
        lines.append(f"- 部署方案（需按客户来源校验）：{bp.deployment_approach}")
    if bp.ai_approach:
        lines.append(f"- AI 方案（人工确认）：{bp.ai_approach}")
    if bp.key_assumptions:
        lines.append(f"- 关键假设：{'; '.join(str(x) for x in bp.key_assumptions)}")
    if bp.open_decisions:
        lines.append(f"- 未决决策（阻塞项）：{'; '.join(str(x) for x in bp.open_decisions)}")
    if bp.human_edited:
        lines.append("- 【人工已定稿】以上方案字段经人工确认，禁止改期、改选型或改写。")
    return lines


def _component_lines(components) -> list[str]:
    lines = []
    for c in components:
        line = f"- {c.name}（{c.type}，状态：{c.status}）"
        if c.technology:
            line += f"\n  技术：{c.technology}"
        if c.responsibility:
            line += f"\n  职责：{c.responsibility}"
        if c.purpose or c.description:
            line += f"\n  用途：{c.purpose or c.description}"
        if c.capabilities:
            line += f"\n  能力：{', '.join(str(x) for x in c.capabilities)}"
        lines.append(line)
    return lines


def _finding_lines(review) -> list[str]:
    if not review:
        return []
    lines = [f"- 总体评分：{review.overall_score}"]
    for key in ("requirement_coverage", "security", "delivery_feasibility"):
        val = (review.scores or {}).get(key)
        lines.append(f"- {key}：{val if val is not None else '—'}")
    findings = review.findings or []
    # D02: full list, ordered by severity so blocking conditions never drop.
    order = {"high": 0, "medium": 1, "low": 2}
    findings = sorted(
        findings,
        key=lambda f: (order.get(f.get("severity", "low"), 9), f.get("title", "")),
    )
    for f in findings:
        line = f"- [{f.get('severity', '—')}] {f.get('title', '')}（状态：{f.get('status', '—')}）"
        if f.get("description"):
            line += f"\n  说明：{f['description']}"
        if f.get("recommendation"):
            line += f"\n  整改建议：{f['recommendation']}"
        if f.get("severity") in ("high", "critical") and f.get("status") != "acknowledged":
            line += "\n  【阻塞条件】未关闭前不得验收。"
        lines.append(line)
    return lines


def _tc_lines(test_cases, req_id_to_code: dict[str, str] | None = None) -> list[str]:
    code_map = req_id_to_code or {}
    lines = []
    for tc in test_cases:
        raw_rids = getattr(tc, "related_requirement_ids", None) or []
        req_codes = [code_map.get(str(rid), str(rid)) for rid in raw_rids]
        basis_raw = str(getattr(tc, "target_basis", None) or "")
        basis_cn = _TARGET_BASIS_LABELS.get(basis_raw, basis_raw or "人工用例")
        status_cn = _TC_STATUS_LABELS.get(str(tc.status or ""), str(tc.status or "待执行"))
        line = (
            f"- {tc.code} {tc.scenario}"
            f"（指标：{tc.metric or '—'}，目标：{tc.target or '—'}，"
            f"方法：{tc.test_method or '—'}，"
            f"目标依据：{basis_cn}，"
            f"关联需求：{'、'.join(req_codes) if req_codes else '—'}，"
            f"状态：{status_cn}）"
        )
        lines.append(line)
    return lines


def _wbs_lines(delivery) -> list[str]:
    if not delivery or not delivery.wbs:
        return []
    lines = []
    for w in delivery.wbs:
        if not isinstance(w, dict):
            lines.append(f"- {w}")
            continue
        lines.append(
            f"- {w.get('code', '')} {w.get('task', '')}"
            f"（阶段：P{w.get('phase', '—')}，负责人：{w.get('owner', '—')}，"
            f"工期：{w.get('duration_days', '—')}天，依赖：{', '.join(w.get('depends_on', []) or []) or '—'}）"
        )
    return lines


def _delivery_lines(delivery) -> list[str]:
    if not delivery:
        return []
    lines = [f"- 状态：{delivery.status}"]
    if delivery.phases:
        for p in delivery.phases:
            if isinstance(p, dict):
                lines.append(
                    f"- 阶段 P{p.get('order', '—')} {p.get('name', '')}"
                    f"（{p.get('duration', '—')}）：{p.get('description', '')}"
                    + (f"；交付物：{', '.join(p.get('deliverables', []) or [])}" if p.get("deliverables") else "")
                )
    if delivery.milestones:
        ms = [
            f"{m.get('name', '')}（{m.get('due_week', '—')}：{m.get('criteria', '')}）"
            for m in delivery.milestones
        ]
        lines.append("- 里程碑：" + "; ".join(ms))
    if delivery.dependencies:
        lines.append(f"- 依赖：{'; '.join(str(d) for d in delivery.dependencies)}")
    if delivery.resources:
        rs = [
            f"{r.get('role', '')}×{r.get('count', '—')}（{r.get('allocation', '—')}：{r.get('focus', '')}）"
            for r in delivery.resources
        ]
        lines.append("- 资源：" + "; ".join(rs))
    if delivery.risks:
        dr = [
            f"{r.get('name', '')}（影响：{r.get('impact', '')}；缓解：{r.get('mitigation', '')}）"
            for r in delivery.risks
        ]
        lines.append("- 交付风险：" + "; ".join(dr))
    if delivery.assumptions:
        lines.append(f"- 假设：{'; '.join(str(a) for a in delivery.assumptions)}")
    return lines


def _build_doc_context(
    *,
    doc_type: str,
    project,
    inputs,
    requirements,
    clarifications,
    risks,
    blueprint,
    components,
    ai_design,
    review,
    poc,
    test_cases,
    delivery,
) -> str:
    """Serialize project data into a full, LLM-consumable fact snapshot."""
    requirements = requirements or []
    clarifications = clarifications or []
    risks = risks or []
    test_cases = test_cases or []
    state = DocumentFactSnapshot.from_loaded(
        requirements, clarifications, risks, blueprint, review, poc, test_cases, delivery
    )
    req_id_to_code = {
        str(getattr(r, "id", "") or ""): str(getattr(r, "code", "") or getattr(r, "id", ""))
        for r in requirements
    }
    stage_raw = str(getattr(project, "stage", None) or "")
    stage_cn = _STAGE_LABELS.get(stage_raw.lower(), stage_raw or "需求调研")
    lines = [
        f"【DOC_TYPE】{doc_type}",
        state.ledger(),
        f"【项目】{project.name}（客户：{project.customer or '—'}，行业：{project.industry or '—'}，"
        f"阶段：{stage_cn}）",
    ]
    # Keep the complete type-critical facts ahead of customer inputs and the
    # potentially enormous requirement inventory. BaseAgent retains its global
    # prefix-only budget policy for all agents.
    if doc_type == "clarification_list":
        lines.append("【澄清清单权威明细】（全部问题；CL 编号仅用于本次文档显示）")
        for n, c in enumerate(sorted(clarifications, key=lambda x: (x.question, getattr(x, 'id', ''))), 1):
            lines.append(f"- CL-{n:03d} 问题：{c.question}；状态：{c.status}；回答：{c.answer or '—'}")
    if doc_type == "risk_register":
        lines.append("【Project Risk Registry 权威明细】（不含 Delivery Planner Risks）")
        for n, r in enumerate(sorted(risks, key=lambda x: (x.title, getattr(x, 'id', ''))), 1):
            lines.append(f"- PR-{n:03d} {r.title}；severity={r.severity}；status={r.status}；描述：{r.description or '—'}")
        lines.append("【Delivery Planner Risks】（独立数据域）")
        for r in (delivery.risks if delivery else []) or []:
            lines.append(f"- {r.get('name', '')}；影响：{r.get('impact', '')}；缓解：{r.get('mitigation', '')}")
    if doc_type in ("executive_summary", "poc_proposal", "implementation_plan"):
        lines.append("【未闭环项目风险】")
        lines.extend(f"- [{r.severity}/{r.status}] {r.title}：{r.description or '—'}" for r in risks if r.status == "open" and r.severity in ("high", "critical"))
        lines.append("【未闭环评审发现】")
        lines.extend(f"- [{f.get('severity')}/{f.get('status')}] {f.get('title')}：{f.get('description', '')}" for f in ((review.findings or []) if review else []) if f.get("severity") in ("high", "critical") and f.get("status") != "acknowledged")
        if doc_type == "executive_summary" and blueprint:
            lines.append("【蓝图待决事项】")
            lines.extend(f"- {item}" for item in (blueprint.open_decisions or []))
    # 关键事实段前置（bug 2026-09-16）：_fit_prompt 超预算时从尾部截断
    # 上下文，而【交付计划】/【WBS】位于 _build_doc_context 末尾，会被整段
    # 切掉——LLM 看不到真实里程碑/WBS 编号，只能自创（M1~M7 / T-xxx），
    # 导致 implementation_plan 质量检查永远报「里程碑/WBS 缺失」。
    # implementation_plan 必须保留交付计划，poc_proposal 必须保留 PoC/测试用例。
    if doc_type == "implementation_plan" and delivery:
        lines.append(
            "【交付计划】（客户节点按 customer_constraint，规划值按 planning_estimate；阶段名称与工期、"
            "里程碑名称必须原样出现在正文）"
        )
        lines += _delivery_lines(delivery)
        if delivery.wbs:
            lines.append(
                "【WBS】（逐条完整列出，编号必须原样保留，禁止截断或新增无来源任务）"
            )
            lines += _wbs_lines(delivery)
    if doc_type == "poc_proposal" and poc:
        lines.append("【PoC】")
        lines.append(f"- 目标：{poc.objective or '—'}")
        if poc.scope:
            lines.append(f"- 范围：{'; '.join(str(x) for x in poc.scope)}")
        if poc.out_of_scope:
            lines.append(f"- 不包含：{'; '.join(str(x) for x in poc.out_of_scope)}")
        if poc.environment:
            lines.append(f"- 环境：{poc.environment}")
        if poc.data:
            lines.append(f"- 数据使用限制（必须保留原文条件）：{'; '.join(str(x) for x in poc.data)}")
        if poc.users:
            lines.append(f"- 试点用户：{'; '.join(str(x) for x in poc.users)}")
        if poc.integrations:
            lines.append(f"- 集成：{'; '.join(str(x) for x in poc.integrations)}")
        if test_cases:
            lines.append("【测试用例】（全部保留，强制用例不得遗漏）")
            lines += _tc_lines(test_cases, req_id_to_code)
    if project.background:
        lines.append(f"【项目背景】{project.background}")
    if project.goals:
        lines.append(f"【项目目标】{project.goals}")
    if inputs:
        lines.append("【客户输入】（原文，可作需求来源引用）")
        for i in inputs:
            # RC4-B1 P0-3: full text when it fits, otherwise an explicit
            # head+tail excerpt — never a silent head-only cut.
            content = customer_input_for_context(i.content or "")
            lines.append(f"- {i.title}（来源：{i.source or '—'}）：{content}")
    if requirements:
        lines.append("【需求】（已确认指标以原文字段为准，禁止改写）")
        lines += [_req_line(r) for r in requirements]
    if clarifications:
        lines.append("【澄清】")
        answered, open_qs = [], []
        for c in clarifications:
            if c.status == "answered" and c.answer:
                answered.append(f"- {c.question}（已回答：{c.answer}）")
            else:
                open_qs.append(f"- {c.question}（状态：{c.status}）")
        if answered:
            lines.append("已确认（不得重新列为待澄清）：")
            lines += answered
        if open_qs:
            lines.append("待澄清：")
            lines += open_qs
    if risks:
        lines.append(
            "【风险】（状态为 open 的未缓解风险必须在正文写明；risk_register 须逐条完整）"
        )
        lines += [
            f"- [{r.severity}] {r.title}（状态：{r.status}；{r.description or '—'}）"
            for r in risks
        ]
        if doc_type == "risk_register":
            lines.append(
                "【风险表述约束】触发条件与缓解措施中出现的任何期限、责任安排"
                "（如‘与客户确认’‘形成书面记录’）必须以来源为准；"
                "来源未给出的期限必须标注‘建议’或‘待确认’，不得写成既定安排。"
            )
    if blueprint:
        lines.append(
            "【方案蓝图】（人工确认字段优先于生成内容；其中「待决事项」"
            "必须逐条写入正文并注明‘待客户确认’，「关键假设」不得省略）"
        )
        # Independent review follow-ups (L2 context fidelity + semantic
        # authorization + trust boundary): the document context must show the
        # real trusted requirement support of delivery_scope integrations, not
        # an unvalidated "无" nor an unrelated UUID. ``inputs`` supplies the
        # anchored customer clause for indirect authorizations.
        lines += _blueprint_lines(
            blueprint, requirements=requirements, customer_inputs=inputs
        )
    if components:
        lines.append("【组件】")
        lines += _component_lines(components)
    if ai_design:
        lines.append("【AI Design】")
        lines.append(f"- 核心能力：{'、'.join(str(x) for x in (getattr(ai_design, 'capabilities', None) or [])) or '—'}")
        lines.append(f"- 模型策略：{ai_design.model_strategy or '—'}")
        lines.append(f"- RAG 架构：{ai_design.rag_strategy or '—'}")
        lines.append(f"- Agent 策略：{ai_design.agent_strategy or '—'}")
        lines.append(f"- 工具策略：{getattr(ai_design, 'tool_strategy', None) or '—'}")
        lines.append(f"- 评估策略：{getattr(ai_design, 'evaluation_strategy', None) or '—'}")
        lines.append(f"- 安全策略：{ai_design.safety_strategy or '—'}")
        if ai_design.rationale:
            lines.append(f"- 决策依据：{'; '.join(str(x) for x in ai_design.rationale)}")
    if review:
        lines.append(
            "【评审】（全部发现项；severity 为 high/critical 且状态非 acknowledged 的，"
            "属于未闭环高危事项，必须在正文逐条写明并注明当前状态与影响，不得略过）"
        )
        lines += _finding_lines(review)
    if poc and doc_type != "poc_proposal":
        lines.append("【PoC】")
        lines.append(f"- 目标：{poc.objective or '—'}")
        if poc.scope:
            lines.append(f"- 范围：{'; '.join(str(x) for x in poc.scope)}")
        if poc.out_of_scope:
            lines.append(f"- 不包含：{'; '.join(str(x) for x in poc.out_of_scope)}")
        if poc.environment:
            lines.append(f"- 环境：{poc.environment}")
        if poc.data:
            lines.append(f"- 数据使用限制（必须保留原文条件）：{'; '.join(str(x) for x in poc.data)}")
        if poc.users:
            lines.append(f"- 试点用户：{'; '.join(str(x) for x in poc.users)}")
        if poc.integrations:
            lines.append(f"- 集成：{'; '.join(str(x) for x in poc.integrations)}")
        if test_cases:
            lines.append("【测试用例】（全部保留，强制用例不得遗漏）")
            lines += _tc_lines(test_cases, req_id_to_code)
    if doc_type == "requirement_analysis":
        lines.append(
            "【测试覆盖关系提示】系统未存储需求-用例映射。若文档需要追溯矩阵，"
            "仅当用例的指标类型能覆盖该需求指标（如性能需求对应延迟/并发类用例、"
            "身份认证需求对应登录/认证类用例）时才声明覆盖；否则必须明确"
            "“需补充对应测试”，不得用准确率/越权类用例冒充性能或 SSO 覆盖。"
        )
    if delivery and doc_type != "implementation_plan":
        lines.append(
            "【交付计划】（客户节点按 customer_constraint，规划值按 planning_estimate；阶段名称与工期、"
            "里程碑名称必须原样出现在正文）"
        )
        lines += _delivery_lines(delivery)
        if delivery.wbs:
            lines.append(
                "【WBS】（逐条完整列出，编号必须原样保留，禁止截断或新增无来源任务）"
            )
            lines += _wbs_lines(delivery)
    return "\n".join(lines)


def _stable_facts(
    project, inputs, requirements, clarifications, risks, blueprint,
    components, ai_design, review, poc, test_cases, delivery,
) -> dict:
    """Deterministic fact snapshot aligned field-for-field with
    _build_doc_context, so stale detection reflects actual generation
    inputs (R02)."""
    return {
        "project": {
            "name": getattr(project, "name", None),
            "customer": getattr(project, "customer", None),
            "industry": getattr(project, "industry", None),
            "background": getattr(project, "background", None),
            "goals": getattr(project, "goals", None),
            "stage": getattr(project, "stage", None),
        },
        "inputs": [
            {
                "id": getattr(i, "id", None),
                "title": i.title,
                "source": i.source,
                # Scope-support rendering can read the full source text around
                # an anchored quote, even outside the LLM's head/tail excerpt.
                "content": i.content,
            }
            for i in (inputs or [])
        ],
        "requirements": [
            {
                "id": getattr(r, "id", None),
                "code": r.code,
                "status": r.status,
                "title": r.title,
                "category": r.category,
                "priority": r.priority,
                "confidence": getattr(r, "confidence", None),
                "description": r.description,
                "source_quote": r.source_quote,
                "source_type": r.source_type,
                "source_id": r.source_id,
            }
            for r in requirements
        ],
        "clarifications": [
            {"id": getattr(c, "id", None), "question": c.question,
             "status": c.status, "answer": c.answer}
            for c in (clarifications or [])
        ],
        "risks": [
            {
                "id": getattr(r, "id", None),
                "severity": r.severity,
                "title": r.title,
                "status": r.status,
                "description": r.description,
            }
            for r in (risks or [])
        ],
        "components": [
            {
                "name": c.name,
                "type": c.type,
                "status": getattr(c, "status", None),
                "technology": c.technology,
                "responsibility": c.responsibility,
                "purpose": c.purpose,
                "description": getattr(c, "description", None),
                "capabilities": c.capabilities,
            }
            for c in (components or [])
        ],
        "ai_design": (
            {
                "capabilities": getattr(ai_design, "capabilities", None),
                "model_strategy": ai_design.model_strategy,
                "rag_strategy": ai_design.rag_strategy,
                "agent_strategy": ai_design.agent_strategy,
                "tool_strategy": getattr(ai_design, "tool_strategy", None),
                "evaluation_strategy": getattr(ai_design, "evaluation_strategy", None),
                "safety_strategy": ai_design.safety_strategy,
                "rationale": ai_design.rationale,
            }
            if ai_design
            else None
        ),
        "poc": (
            {
                "objective": poc.objective,
                "scope": poc.scope,
                "out_of_scope": poc.out_of_scope,
                "environment": poc.environment,
                "data": poc.data,
                "users": poc.users,
                "integrations": poc.integrations,
                "status": poc.status,
            }
            if poc
            else None
        ),
        "findings": [
            {
                "severity": f.get("severity"),
                "title": f.get("title"),
                "status": f.get("status"),
                "description": f.get("description"),
                "recommendation": f.get("recommendation"),
            }
            for f in (review.findings if review else []) or []
        ],
        "review_state": (
            {"overall_score": review.overall_score, "scores": review.scores,
             "status": getattr(review, "status", None)} if review else None
        ),
        "test_cases": [
            {
                "code": tc.code,
                "scenario": getattr(tc, "scenario", None),
                "description": getattr(tc, "description", None),
                "metric": tc.metric,
                "target": tc.target,
                "test_method": tc.test_method,
                "related_requirement_ids": getattr(tc, "related_requirement_ids", None) or [],
                "target_basis": getattr(tc, "target_basis", None),
                "status": tc.status,
            }
            for tc in (test_cases or [])
        ],
        "wbs": [
            {k: w.get(k) for k in ("code", "task", "phase", "owner", "duration_days", "depends_on")}
            if isinstance(w, dict) else w
            for w in (delivery.wbs if delivery else []) or []
        ],
        "milestones": list((delivery.milestones if delivery else []) or []),
        "phases": list((delivery.phases if delivery else []) or []),
        "dependencies": list((delivery.dependencies if delivery else []) or []),
        "resources": list((delivery.resources if delivery else []) or []),
        "delivery_risks": list((delivery.risks if delivery else []) or []),
        "assumptions": list((delivery.assumptions if delivery else []) or []),
        "delivery_status": delivery.status if delivery else None,
        "blueprint": (
            {
                "business_goal": blueprint.business_goal,
                "solution_overview": blueprint.solution_overview,
                "design_principles": blueprint.design_principles,
                "key_integrations": blueprint.key_integrations,
                "security_approach": blueprint.security_approach,
                "deployment_approach": blueprint.deployment_approach,
                "ai_approach": blueprint.ai_approach,
                "key_assumptions": blueprint.key_assumptions,
                "open_decisions": blueprint.open_decisions,
                "human_edited": blueprint.human_edited,
            }
            if blueprint
            else None
        ),
    }


def _drop_nones(obj):
    if isinstance(obj, dict):
        return {k: _drop_nones(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [_drop_nones(v) for v in obj]
    return obj


def _order_independent(obj):
    """Canonical form of the fact snapshot: same facts, same hash.

    The fact queries order by ``created_at`` only, and every row written inside
    one transaction shares that timestamp (Postgres ``now()`` is the
    transaction clock), so tied rows come back in whatever physical order the
    plan happens to use. Hashing the raw arrays therefore made the fingerprint
    depend on row order, not on content: two reads of the same unchanged
    project could hash differently and mark a freshly generated document stale
    ("1 份文档的来源数据已变化") for no reason. Sorting each list by its
    canonical JSON makes the hash a pure function of the fact *set*.
    """
    if isinstance(obj, dict):
        return {k: _order_independent(v) for k, v in obj.items()}
    if isinstance(obj, list):
        items = [_order_independent(v) for v in obj]
        return sorted(
            items,
            key=lambda v: json.dumps(
                v, ensure_ascii=False, sort_keys=True, default=str
            ),
        )
    return obj


def fingerprint_loaded_facts(
    project, inputs, requirements, clarifications, risks, blueprint,
    components, ai_design, review, poc, test_cases, delivery,
) -> str:
    """Fingerprint exactly the objects loaded for one generation."""
    facts = _stable_facts(
        project, inputs, requirements, clarifications, risks, blueprint,
        components, ai_design, review, poc, test_cases, delivery,
    )
    payload = json.dumps(
        _order_independent(_drop_nones(facts)), ensure_ascii=False,
        sort_keys=True, default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:64]


def compute_source_fingerprint(db: Session, project_id: str) -> str:
    """Hash of the current structured facts that feed document generation.

    R02: covers every field serialized into the LLM context (project,
    customer inputs, clarifications, risks, components, ai_design, PoC
    data/environment/users/integrations, blueprint, review, test cases and
    the delivery plan), so a change to any generation input invalidates
    previously generated documents (stale).

    The hash is taken over ``_order_independent`` facts: it must identify the
    fact *set*, never the order a tied ``ORDER BY`` happened to return."""
    project = db.get(Project, project_id)
    inputs = list_inputs(db, project_id)
    requirements = list_requirements(db, project_id)
    clarifications = list_clarifications(db, project_id)
    risks = list_risks(db, project_id)
    blueprint = get_blueprint(db, project_id)
    components = list_components(db, project_id) if blueprint else []
    ai_design = db.scalar(
        select(AIDesign).where(AIDesign.project_id == project_id)
    )
    reviews = list_reviews(db, project_id)
    review = reviews[0] if reviews else None
    poc = get_poc(db, project_id)
    test_cases = list_test_cases(db, project_id) if poc else []
    delivery = get_delivery(db, project_id)
    return fingerprint_loaded_facts(
        project, inputs, requirements, clarifications, risks, blueprint,
        components, ai_design, review, poc, test_cases, delivery,
    )


def _cn_status_enums(content: str) -> str:
    """Deterministic English→Chinese status mapping for LLM-generated content.

    Template documents already render Chinese statuses (document_generator);
    LLM documents may emit raw enums (proposed/confirmed/rejected) in table
    cells and prose. Replacement is conservative: standalone words only (never
    inside another word), and `open` is deliberately left alone because it is
    too common in legitimate prose (open source, open question).
    """
    text = content or ""
    for en, cn in (
        ("pending_confirmation", "待确认"),
        ("functional_acceptance", "功能验收"),
        ("delivery_scope", "本期交付"),
        ("existing_context", "既有背景系统"),
        ("proposed", "待确认"),
        ("confirmed", "已确认"),
        ("rejected", "已拒绝"),
    ):
        text = re.sub(rf"(?<![A-Za-z_]){en}(?![A-Za-z_])", cn, text)
    # Strip leaked internal ledger / state debug strings from customer prose.
    text = re.sub(r"[（(]?\s*Delivery[：:]\s*exists\s*=\s*false\s*[）)]?", "", text, flags=re.I)
    text = re.sub(r"[（(]?\s*AI Design MISSING\s*[）)]?", "（AI 能力设计待补充）", text)
    text = re.sub(r"\bexists\s*=\s*(?:false|true)\b", "", text, flags=re.I)
    return text


def confirmation_summary(db: Session, project_id: str) -> dict:
    """Data-confirmation snapshot of the project: is the *underlying data*
    customer-confirmed, independent of `verification_status` (document
    faithfulness)? A document can be "verified" (faithful to the data) and
    still be a draft (the data itself is not confirmed).

    Draft when: no requirements yet, any requirement not confirmed, or any
    clarification not answered. Returns:
    {"draft": bool, "status": "草案"|"已确认", "detail": str, "reasons": [str]}
    """
    requirements = list_requirements(db, project_id)
    clarifications = list_clarifications(db, project_id)
    total = len(requirements)
    confirmed = sum(1 for r in requirements if r.status == "confirmed")
    ct = len(clarifications)
    answered = sum(1 for c in clarifications if c.status == "answered")
    reasons: list[str] = []
    if total == 0:
        reasons.append("尚无需求（未冻结）")
    elif confirmed < total:
        reasons.append(f"{total - confirmed} 条需求未确认")
    if ct and answered < ct:
        reasons.append(f"{ct - answered} 条澄清未回答")
    draft = bool(reasons)
    detail = f"需求 {confirmed}/{total} 已确认"
    if ct:
        detail += f" · 澄清 {answered}/{ct} 已回答"
    else:
        detail += " · 无澄清问题"
    return {
        "draft": draft,
        "status": "草案" if draft else "已确认",
        "detail": detail,
        "reasons": reasons,
    }


def _inject_doc_status(content: str, confirmation: dict) -> str:
    """Append a `数据状态` line to the document header blockquote so every
    exported copy (md/docx/pdf/pptx) states whether the underlying data has
    been customer-confirmed. Applied uniformly after generation, so both the
    template path and the LLM path carry the same marker."""
    line = f"> 数据状态：{confirmation['status']}（{confirmation['detail']}）"
    text = content or ""
    lines = text.splitlines()
    # Find the header blockquote: a run of lines starting with ">" right after
    # the H1 title, and insert the status line at the end of that run.
    for i, ln in enumerate(lines):
        if ln.startswith("# "):
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j < len(lines) and lines[j].lstrip().startswith(">"):
                k = j
                while k < len(lines) and lines[k].lstrip().startswith(">"):
                    k += 1
                lines.insert(k, line)
                return "\n".join(lines)
            break
    # Fallback: put it right after the first heading (any level).
    for i, ln in enumerate(lines):
        if ln.startswith("#"):
            return (
                "\n".join(lines[: i + 1])
                + "\n\n"
                + line
                + "\n\n"
                + "\n".join(lines[i + 1:])
            )
    return line + "\n\n" + text


def _needs_requirement_detail(content: str, r, *, check_quote: bool) -> bool:
    """True when the body does not already carry this requirement's numeric
    metrics (and, when `check_quote`, its source quote)."""
    compact = re.sub(r"\s+", "", re.sub(r"[*_`#>|]+", "", content or ""))
    for met in _extract_metrics(getattr(r, "description", "") or ""):
        if f"{met['value']:g}{met['unit']}" not in compact:
            return True
    if not check_quote:
        return False
    quote = getattr(r, "source_quote", None)
    if quote and re.sub(r"\s+", "", quote) not in compact:
        return True
    return False


REQUIREMENT_APPENDIX_HEADING = "## 需求原文补录"


def _inject_requirement_details(content: str, requirements, doc_type: str) -> str:
    """Append the requirement details the body failed to cover, verbatim.

    为什么需要（2026-09-16 实测）：文档正文由 LLM 生成，即使用户上下文里
    `_req_line()` 已经给出完整 description + source_quote，并写明「已确认指标
    以原文字段为准，禁止改写」，模型仍会把数字与来源摘要掉。随后的 R01 校验
    报「指标缺失 / 来源引用缺失」，而用户在界面上无处可改——只能反复重新生成、
    反复踩同一个坑（大型企业项目实测：多类文档同时触发该问题）。

    这里不重写正文、不编造内容：只把**尚未被正文覆盖**的需求原文细节整理成
    一个附录小节（原文照抄），使交付件完整、使核验反映真实覆盖度。

    范围与校验器逐类型对齐，不做无谓补录：
    - 需求清单文档：所有非 rejected 需求，含数值与 confirmed 来源引用；
    - narrative 文档：仅已确认 P0 需求的数值（引用是清单文档的职责）；
    - 其它类型（风险登记、澄清清单等）：校验器不检查需求指标 → 不补录。
    幂等——重新生成时先剥离旧附录再按当前正文重新判定。
    """
    text = content or ""
    if REQUIREMENT_APPENDIX_HEADING in text:
        text = text[: text.index(REQUIREMENT_APPENDIX_HEADING)].rstrip() + "\n"

    is_inventory = doc_type == "requirement_analysis"
    is_narrative = doc_type in NARRATIVE_DOC_TYPES
    if not (is_inventory or is_narrative):
        return text

    entries: list[str] = []
    for r in requirements or []:
        status = getattr(r, "status", None)
        if status == "rejected":
            continue
        if is_narrative and not (
            status == "confirmed" and getattr(r, "priority", None) == "P0"
        ):
            continue
        if not _needs_requirement_detail(text, r, check_quote=is_inventory):
            continue
        detail = (getattr(r, "description", None) or "").strip()
        if not detail:
            continue
        block = f"- **{r.code}** {detail}"
        quote = (getattr(r, "source_quote", None) or "").strip()
        if quote and is_inventory:
            block += f"\n  来源引用：{quote}"
        entries.append(block)

    if not entries:
        return text

    return (
        text.rstrip()
        + "\n\n"
        + REQUIREMENT_APPENDIX_HEADING
        + "\n\n> 以下条目在正文中未被完整覆盖，按需求基线原文照录，供核对与验收引用。\n\n"
        + "\n".join(entries)
        + "\n"
    )


# ---------------------------------------------------------------------------
# B2-R4 / F-P1-2 + I-1: document generation degradation audit
# ---------------------------------------------------------------------------
# 为什么需要：文档生成有三条会「悄悄降级」到确定性模板的出口——LLM 未配置、
# LLM 调用/续写（8192 输出上限的续写）预算耗尽、LLM 抛错或输出被结构事实
# 校验拒绝。模板兜底本身合法，但此前降级不落库，事后无法回答「这份文档为什么
# 是残缺的 / 是不是降级产物」。
#
# 口径（测试钉住，别改）：
#   * generation_audit 只要文档生成成功就写一个对象，绝不用「字段缺失 / 空
#     jsonb」表示正常——列非空且缺失会被误读成「未采集」；
#   * 完整 LLM 生成 -> {"degraded": false, "reason": null, "stage": "completed"}；
#   * 任一降级出口   -> {"degraded": true, "reason": <code>, "stage": <step>}。
# 审计是旁证：写入失败只记日志，绝不让文档生成整体失败（见 _safe_set_...）。
_GENERATION_STAGE_COMPLETED = "completed"

# reason code -> (stage, 人类可读 detail)
_DEGRADATION_TEXT: dict[str, tuple[str, str]] = {
    "llm_not_configured": (
        "llm_invocation",
        "LLM 未配置或未启用，文档改由确定性模板生成。",
    ),
    "llm_budget_exhausted": (
        "llm_continuation",
        "LLM 输出被长度上限截断且调用/续写预算耗尽，文档未由 LLM 写完，"
        "改由确定性模板生成。",
    ),
    "llm_call_failed": (
        "llm_invocation",
        "LLM 调用在重试后仍然失败，文档改由确定性模板生成。",
    ),
    "llm_output_rejected": (
        "post_generation_guard",
        "LLM 输出因过短或与结构化项目事实冲突被拒绝，文档改由确定性模板生成。",
    ),
}


def classify_document_degradation(
    status: str, llm_content: str, llm_conflicts: list,
    degradation_hint: str | None = None,
) -> str | None:
    """本次文档生成走了哪条降级出口；完整 LLM 生成返回 None。

    这是「是否降级 / 降级原因」的唯一判定点：分支选择与审计写入共用它，
    杜绝「走了模板却没记降级」或「记了降级却发了 LLM 内容」这类漂移。

    `degradation_hint` 来自 DocumentAgent.degradation_reason —— 预算耗尽与
    普通调用失败在 status 上都是 "failed"，只能靠 agent 显式区分。
    """
    if status == "success" and len(llm_content or "") >= 80 and not llm_conflicts:
        return None
    if status == "fallback":
        return "llm_not_configured"
    if status == "failed":
        if degradation_hint == "llm_budget_exhausted":
            return "llm_budget_exhausted"
        return "llm_call_failed"
    # success 但内容被拒（过短 / 结构冲突）：同样是 LLM 输出未能交付。
    return "llm_output_rejected"


def _build_generation_audit(
    *, doc_type: str, reason: str | None, run: object
) -> dict:
    """构造 generation_audit 对象（自解释：degraded/reason/detail/stage/...）。"""
    generation_id = getattr(run, "id", None)
    at = datetime.now(timezone.utc).isoformat()
    if reason is None:
        return {
            "degraded": False,
            "reason": None,
            "detail": "LLM 完整生成，未降级。",
            "stage": _GENERATION_STAGE_COMPLETED,
            "document_type": doc_type,
            "source_type": "llm",
            "generation_id": generation_id,
            "at": at,
        }
    stage, detail = _DEGRADATION_TEXT.get(
        reason, ("unknown", "未归类的文档生成降级。")
    )
    return {
        "degraded": True,
        "reason": reason,
        "detail": detail,
        "stage": stage,
        "document_type": doc_type,
        "source_type": "template",
        "generation_id": generation_id,
        "at": at,
    }


def _safe_set_generation_audit(
    doc: Document, *, doc_type: str, reason: str | None, run: object
) -> None:
    """把降级审计写到文档行；审计是旁证，写入失败绝不让生成整体失败。

    写入失败时 doc.generation_audit 保持未赋值，落库走列默认值（空对象），
    与「正常但未采集」在本实现中不会混淆——正常路径一定写 degraded=false。
    """
    try:
        doc.generation_audit = _build_generation_audit(
            doc_type=doc_type, reason=reason, run=run
        )
    except Exception:  # noqa: BLE001 - 审计旁证，绝不外抛
        logger.exception(
            "文档生成审计写入失败（doc_type=%s, reason=%s），已忽略，生成继续。",
            doc_type,
            reason,
        )


def generate_document(
    db: Session, project_id: str, payload: DocumentGenerate,
    expected_source_hash: str | None = None,
) -> Document:
    try:
        validate_doc_type(payload.doc_type)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    # P0-Q5: a deliverable document is a *formal* downstream result. While the
    # latest Review carries a blocking quality finding, generating it would
    # launder rejected content into the customer-facing pack (RC4-B1: documents
    # were produced on top of an out-of-scope AI design Review had just found).
    # R2-SOL-02 (F4): the Solution context-integrity gate does NOT block
    # generation here — drafts stay producible — but the document layer forces
    # ``needs_review`` below whenever the integrity state is not FULL, so a
    # partial-context solution can never be exported as "已核对".
    from app.services.review_gate import require_no_blocking_review

    require_no_blocking_review(
        db, project_id, "文档生成", check_solution_integrity=False
    )

    # Sprint 20-D1: bump version on regeneration of the same doc_type
    latest_same = (
        db.scalar(
            select(Document)
            .where(Document.project_id == project_id, Document.doc_type == payload.doc_type)
            .order_by(Document.created_at.desc())
            .limit(1)
        )
        if hasattr(Document, "version")
        else None
    )
    next_version = "1.0"
    if latest_same is not None:
        prev = getattr(latest_same, "version", None) or "1.0"
        try:
            next_version = f"{round(float(prev) + 0.1, 1):g}"
        except (TypeError, ValueError):
            next_version = "1.1"

    ai_design = db.scalar(select(AIDesign).where(AIDesign.project_id == project_id))
    blueprint = get_blueprint(db, project_id)
    components = list_components(db, project_id) if blueprint else []
    reviews = list_reviews(db, project_id)
    review = reviews[0] if reviews else None
    poc = get_poc(db, project_id)
    test_cases = list_test_cases(db, project_id) if poc else []

    inputs = list_inputs(db, project_id)
    requirements = list_requirements(db, project_id)
    clarifications = list_clarifications(db, project_id)
    risks = list_risks(db, project_id)
    delivery = get_delivery(db, project_id)

    # The agent records its run with a commit. Freeze loaded ORM facts before
    # that commit can expire them; every downstream step uses these same values.
    (project, inputs, requirements, clarifications, risks, blueprint,
     components, ai_design, review, poc, test_cases, delivery) = deepcopy((
        project, inputs, requirements, clarifications, risks, blueprint,
        components, ai_design, review, poc, test_cases, delivery,
    ))
    generation_source_hash = fingerprint_loaded_facts(
        project, inputs, requirements, clarifications, risks, blueprint,
        components, ai_design, review, poc, test_cases, delivery,
    )
    if expected_source_hash is not None and generation_source_hash != expected_source_hash:
        raise HTTPException(status_code=409, detail="批量生成期间源数据已变化，请重新生成")
    state = DocumentFactSnapshot.from_loaded(
        requirements, clarifications, risks, blueprint, review, poc, test_cases, delivery
    )

    context = _build_doc_context(
        doc_type=payload.doc_type,
        project=project,
        inputs=inputs,
        requirements=requirements,
        clarifications=clarifications,
        risks=risks,
        blueprint=blueprint,
        components=components,
        ai_design=ai_design,
        review=review,
        poc=poc,
        test_cases=test_cases,
        delivery=delivery,
    )
    basis = build_delivery_basis(inputs, requirements, clarifications, blueprint, delivery)
    if payload.doc_type in DEPLOYMENT_DOC_TYPES:
        # Prioritize trusted deployment facts before the historical blueprint.
        context = render_deployment_basis_section(basis["deployment"]) + "\n" + context
    document_agent = DocumentAgent()
    status, llm_content, _run = document_agent.run_document(
        db, project_id, task=f"生成文档（{payload.doc_type}）", input_context=context
    )
    llm_conflicts = (
        check_document_state_consistency(
            payload.doc_type, llm_content, state, clarifications, risks
        )[0] if status == "success" else []
    )
    advisory_warnings: list[str] = []
    if llm_conflicts:
        logger.warning("document LLM body flagged by state consistency check (kept as needs_review): %s", llm_conflicts)
        advisory_warnings.extend(llm_conflicts)
    # Keep valid LLM prose instead of discarding it to a skeletal template on
    # regex false positives; surface any consistency notes as review warnings.
    degradation_reason = classify_document_degradation(
        status, llm_content, [], document_agent.degradation_reason
    )
    if degradation_reason is None:
        title = _extract_title(llm_content, payload.doc_type)
        llm_content = llm_content.replace(
            "· SolutionPilot Document Center", "· Confidential"
        ).replace(
            "SolutionPilot Document Center ·", "Confidential ·"
        )
        doc = Document(
            project_id=project_id,
            doc_type=payload.doc_type,
            title=title,
            content=llm_content,
            source_type="llm",
            version=next_version,
        )
    else:
        title, content = generator.generate_document(
            project=project,
            inputs=inputs,
            requirements=requirements,
            clarifications=clarifications,
            risks=risks,
            blueprint=blueprint,
            components=components,
            ai_design=ai_design,
            review=review,
            poc=poc,
            test_cases=test_cases,
            delivery=delivery,
            doc_type=payload.doc_type,
        )
        doc = Document(
            project_id=project_id,
            doc_type=payload.doc_type,
            title=title,
            content=content,
            source_type="template",
            version=next_version,
        )

    # B2-R4 文档降级留痕：把本次是「完整 LLM 生成」还是「走了哪条降级出口」
    # 写到行上；审计为旁证，写入异常不阻断生成（_safe_set_... 内部兜底）。
    _safe_set_generation_audit(
        doc, doc_type=payload.doc_type, reason=degradation_reason, run=_run
    )

    # Product fix (2026-09-16): every document — template or LLM, however it
    # was generated — must state the data-confirmation level on export, so a
    # "verified" doc can never silently read as customer-confirmed. Applied
    # before the quality check so `_quality_check_detailed` validates the final
    # content that actually ships. LLM content also gets its status enums
    # normalized to Chinese (template content has none left).
    # B2-04 (RC4 Exit P1-04): deterministic ★ / ▲ tender-response matrix.
    # Built clause-first from the customer inputs (marker is source truth),
    # injected AFTER generation on BOTH the LLM and template paths, and handed
    # to the quality check below so completeness is validated on the exact
    # content that ships. No DB schema is involved — the mapping is derived
    # from CustomerInput + Requirement.source_id + anchored source_quote.
    tender_index: TenderResponseIndex = build_tender_response_index(
        inputs, requirements
    )
    # B2-05 (P1-05/06/07): deterministic delivery basis (schedule / migration /
    # environment provenance) built from customer-grounded material only and
    # injected AFTER generation on BOTH the LLM and template paths — exactly
    # like the tender matrix. No-op for projects without the relevant facts.
    if payload.doc_type in DEPLOYMENT_DOC_TYPES:
        violations = deployment_grounding_violations(doc.content, basis["deployment"])
        if violations:
            advisory_warnings.extend(
                f"部署表述待确认：{v}" for v in violations
            )
    if payload.doc_type in ("technical_proposal", "solution_proposal"):
        from app.services.proposal_diagram import MARK, snapshot as arch_snapshot
        if not MARK.search(doc.content) and blueprint and components:
            snap = arch_snapshot(
                components,
                requirements,
                getattr(blueprint, "key_integrations", None) or [],
                project_id=str(project_id),
            )
            # Embed only the invisible diagram snapshot comment so DOCX/PDF
            # export and Web preview render the architecture diagram cleanly
            # without duplicating a 160-line mechanical template appendix.
            doc.content = doc.content.rstrip() + "\n\n" + snap + "\n"
    doc.content = _cn_status_enums(doc.content)
    doc.content = _inject_requirement_details(
        doc.content, requirements, payload.doc_type
    )
    doc.content = _inject_doc_status(
        doc.content, confirmation_summary(db, project_id)
    )
    doc.content = inject_tender_response(
        doc.content, tender_index, payload.doc_type
    )
    doc.content = inject_delivery_basis(
        doc.content, basis, payload.doc_type
    )
    if payload.doc_type in DEPLOYMENT_DOC_TYPES:
        final_violations = deployment_grounding_violations(doc.content, basis["deployment"])
        if final_violations:
            advisory_warnings.extend(
                f"部署表述待确认：{v}" for v in final_violations
            )

    # D04: deterministic verification metadata (non-blocking warnings so users
    # keep the generated document and review highlighted callouts).
    conflicts, _omissions = check_document_state_consistency(
        payload.doc_type, doc.content, state, clarifications, risks
    )
    if conflicts:
        advisory_warnings.extend(conflicts)
    advisory_warnings = list(dict.fromkeys(advisory_warnings))
    if advisory_warnings:
        doc.generation_audit = {**(doc.generation_audit or {}), "warnings": advisory_warnings}
    # A concurrent source edit must never be represented as a fresh document.
    # Expire the identity map so the current fingerprint sees committed edits
    # from another session, including edits made while the provider was running.
    db.expire_all()
    if compute_source_fingerprint(db, project_id) != generation_source_hash:
        raise HTTPException(status_code=409, detail="源数据在文档生成期间发生变化，请重新生成")
    doc.source_hash = generation_source_hash
    verified, facts, targets = _quality_check_detailed(
        payload.doc_type,
        doc.content,
        requirements,
        review,
        poc,
        test_cases,
        delivery,
        blueprint,
        risks,
        clarifications=clarifications,
        state=state,
        project=project,
        tender=tender_index,
        basis=basis,
    )
    # R2-SOL-02 (F4): 文档事实核验成功 ≠ Solution 上下文完整。方案生成时存在
    # 上下文压缩（PARTIAL）、无法证明（UNKNOWN）或证明已失效（STALE）时，
    # verification_status 强制 needs_review，并在 missing_facts 中保留明确
    # 待核对原因；文档仍可生成（草稿能力），但不会冒充验收就绪的正式交付件。
    # no_solution（项目尚无蓝图，文档不基于方案）与 HUMAN_EDITED（上下文完整、
    # 方案含人工编辑）不触发强制待核对——前者是合法早期阶段，后者由人工介入
    # 确认。数据确认状态（confirmation_summary）与文档核验状态保持独立。
    from app.services.solution_integrity import integrity_status

    integrity = integrity_status(db, project_id)
    missing = [{"fact": f, "target": t} for f, t in zip(facts, targets)]
    for warn in advisory_warnings:
        missing.append({"fact": warn, "target": "document_review"})
    if integrity["state"] in ("PARTIAL", "UNKNOWN", "STALE"):
        missing.append(
            {
                "fact": (
                    f"方案生成时部分上下文经过压缩（{integrity['state']}），"
                    "建议交付前人工核对关键需求覆盖情况。"
                ),
                "target": "solution_integrity",
            }
        )
    doc.verification_status = (
        "verified"
        if verified and not advisory_warnings and integrity["state"] not in ("PARTIAL", "UNKNOWN", "STALE")
        else "needs_review"
    )
    doc.missing_facts = missing
    db.add(doc)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="文档版本并发写入冲突（同类型同版本已存在），请重试",
        ) from None
    db.refresh(doc)
    return doc


def delete_document(db: Session, project_id: str, doc_id: str) -> None:
    doc = get_document(db, doc_id)
    if doc.project_id != project_id:
        raise HTTPException(status_code=404, detail="Document not found")
    db.delete(doc)
    db.commit()


# R2-SOL-02 Repair F2: 呈现层"有效核验状态"。当前 Solution 完整性不足
# （PARTIAL / UNKNOWN / STALE）时，已 verified 的历史文档在列表、单文件导出、
# 交付打包中统一降级为待核对——但**不改写历史文档行**：行内 verification_status
# 保留原值（那是文档自身事实核验的结果），降级只发生在呈现/导出时刻，由
# 完整性状态机确定性给出，杜绝"旧文档继续被误呈现为已通过全部交付核验"。
# 与原文档自身事实核验、来源指纹 stale 两个维度正交并存。
_PRESENTED_NEEDS_REVIEW_STATES = ("PARTIAL", "UNKNOWN", "STALE")


def _doc_view(doc: Document, status: str, missing_facts: list) -> Any:
    """非 ORM 的 Document 渲染视图：复制已加载列属性并覆盖核验字段。

    导出渲染函数只读属性。用普通对象而非修改 ORM 行，保证任何导出路径都
    不会触发 SQLAlchemy autoflush 把降级状态写回历史文档行。
    """
    view = type("_DocumentRenderView", (), {})()
    for key, value in doc.__dict__.items():
        if not key.startswith("_"):
            setattr(view, key, value)
    view.verification_status = status
    view.missing_facts = missing_facts
    return view


def effective_verification_status(
    db: Session, project_id: str, doc: Document,
    solution_status: tuple[dict, dict] | None = None,
) -> tuple[str, list[dict], str | None]:
    """返回 (呈现核验状态, 附加待核对事实, 完整性状态)。

    仅当文档自身 verified 且当前 Solution 完整性 ∈ {PARTIAL, UNKNOWN, STALE}
    时降级为 needs_review，并给出确定性原因；其余情况保持文档自身状态。
    与 stale（来源指纹）正交：来源指纹不变时，方案完整性降级仍会生效。
    """
    base = getattr(doc, "verification_status", None) or "needs_review"
    if base != "verified":
        return base, [], None
    from app.services.document_semantics import critical_document_issues
    body_issues = critical_document_issues(getattr(doc, "doc_type", None), getattr(doc, "content", ""), list_requirements(db, project_id))
    if body_issues:
        return "needs_review", body_issues, None
    from app.services.solution_integrity import integrity_status

    integrity = solution_status[0] if solution_status else integrity_status(db, project_id)
    state = integrity.get("state") if isinstance(integrity, dict) else None
    from app.services.solution_semantics import semantic_status

    semantics = solution_status[1] if solution_status else semantic_status(db, project_id, integrity)
    if semantics["state"] not in ("PASS", "NOT_APPLICABLE"):
        return ("needs_review", [{"fact": "当前关键需求承接未通过：" + semantics["state"],
                                  "target": "solution_semantics"}], state)
    if state in _PRESENTED_NEEDS_REVIEW_STATES:
        return (
            "needs_review",
            [
                {
                    "fact": (
                        f"当前 Solution 上下文完整性为 {state}（{integrity.get('reason', '')}）；"
                        "本文档自身的来源事实核验仍成立，但当前方案未证明基于完整上下文，"
                        "需重新核对后再作为交付件。"
                    ),
                    "target": "solution_integrity",
                }
            ],
            state,
        )
    return base, [], state


def purge_old_versions(db: Session, project_id: str) -> dict:
    """Delete every non-latest document row per doc_type (Sprint 61).

    Each regeneration persists a NEW row and the list renders the full
    history flat, so long-running projects pile up dozens of stale versions
    that users had to remove one by one. The newest row (created_at) per
    doc_type always survives; returns {deleted, kept} counts.
    """
    docs = list(
        db.scalars(
            select(Document)
            .where(Document.project_id == project_id)
            .order_by(Document.doc_type, Document.created_at.asc())
        ).all()
    )
    newest: dict[str, Document] = {}
    for d in docs:
        newest[d.doc_type] = d  # ascending order → last row per type wins
    # Protect manually edited versions (`source_type == "manual"`) so bulk
    # cleanup never destroys human revisions.
    stale = [
        d for d in docs
        if newest[d.doc_type].id != d.id and getattr(d, "source_type", None) != "manual"
    ]
    for d in stale:
        db.delete(d)
    db.commit()
    return {"deleted": len(stale), "kept": len(docs) - len(stale)}


def _split_missing(items) -> tuple[list[str], list]:
    """Normalize stored missing_facts (dict {fact,target} or legacy str) into
    parallel (facts, targets) lists for API output."""
    facts: list[str] = []
    targets: list = []
    for it in items or []:
        if isinstance(it, dict):
            facts.append(it.get("fact", ""))
            targets.append(it.get("target"))
        else:
            facts.append(str(it))
            targets.append(None)
    return facts, targets


def package_deliverables(db: Session, project_id: str) -> tuple[bytes, list[dict]]:
    """Bundle md/docx/pdf exports of every **existing** document type, plus an
    index README and the full machine-readable manifest, into a ZIP.
    Returns (zip_bytes, manifest).

    Sprint 33 — this used to generate every missing document type first. That
    made a GET do up to eight `DocumentAgent` LLM calls while holding a database
    connection: a direct §5.9 violation (long work in a synchronous request), and
    the main way the 15-connection pool got exhausted for every other request.
    Packaging now reports what is missing instead of silently filling it in;
    callers generate via `POST /documents/generate`.
    """

    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    # list_documents() is ordered newest-first, so keep the FIRST occurrence of
    # each type — a plain dict comprehension would keep the OLDEST draft.
    existing: dict[str, Document] = {}
    for d in list_documents(db, project_id):
        existing.setdefault(d.doc_type, d)

    # A type counts as packageable only when it actually has content; an empty
    # draft would otherwise ship as three empty files.
    packaged = {
        t: d for t, d in existing.items() if (d.content or "").strip()
    }
    missing_types = [t for t in DOCUMENT_TYPES if t not in packaged]
    if not packaged:
        # Nothing to bundle. An empty ZIP with a README listing nothing would
        # look like success; say what is wrong instead.
        raise HTTPException(
            status_code=409,
            detail=(
                "尚未生成任何文档，无法打包交付包。"
                "请先通过 POST /documents/generate 生成文档类型。"
            ),
        )

    # Sprint 33: computed ONCE. This used to sit inside the per-document loop
    # below, where it issued 11 SELECTs for each of the 8 document types — 88 of
    # the request's 91 statements were the same 11 queries run eight times. The
    # fingerprint depends only on (db, project_id), neither of which changes.
    current_hash = compute_source_fingerprint(db, project_id)


    manifest: list[dict] = []
    confirmation = confirmation_summary(db, project_id)
    # One current-solution proof per package request, never a cross-request
    # cache: human edits must invalidate semantic PASS immediately.
    solution_status = None
    if any(d.verification_status == "verified" for d in packaged.values()):
        from app.services.solution_integrity import integrity_status
        from app.services.solution_semantics import semantic_status

        integrity = integrity_status(db, project_id)
        solution_status = (integrity, semantic_status(db, project_id, integrity))
    zip_buffer = BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for doc_type in DOCUMENT_TYPES:
            doc = packaged.get(doc_type)
            if doc is None:
                continue
            # Repair F2: 交付包与单文件导出同口径——当前完整性不足时已 verified
            # 的历史文档在包内 md/docx/pdf、manifest、README 中统一呈现为待核对，
            # 只读降级，不写回历史行。
            eff_status, eff_facts, _state = effective_verification_status(
                db, project_id, doc, solution_status
            )
            if eff_status != doc.verification_status:
                render_doc = _doc_view(
                    doc, eff_status, (doc.missing_facts or []) + eff_facts
                )
            else:
                render_doc = doc
            label = DOCUMENT_TYPE_LABELS.get(doc_type, doc_type)
            base = f"docs/{doc_type}"
            # Repair 02-A: ZIP 内 Markdown 与单文件 MD 导出**同口径**——同样经过
            # render_export_status_md + _inject_export_status_block，使用 effective
            # 核验状态。PARTIAL/UNKNOWN/STALE 下原 verified 文档在包内 Markdown
            # 正文同样明确标记“待核对”；FULL verified 文档表现与单文件导出一致。
            # 只读渲染（render_doc 为普通对象），历史 ORM 行不被改写。
            md_block = render_export_status_md(render_doc, confirmation)
            md_content = _inject_export_status_block(render_doc.content, md_block)
            # Markdown is the document body itself, so it cannot fail to render.
            zf.writestr(f"{base}.md", md_content.encode("utf-8"))
            formats = ["md"]
            export_errors: dict[str, str] = {}
            # RC4-B1: docx/pdf rendering is best-effort per document. One
            # unrenderable document (reportlab refuses to split a table row that
            # is taller than the page frame — see documents_export.py) used to
            # abort the whole ZIP with a 500 and hand the caller nothing at all,
            # not even the Markdown already written. A bad format is now dropped
            # from the package and reported in the manifest / README instead.
            for fmt, export in (("docx", _export_docx), ("pdf", _export_pdf)):
                try:
                    rendered = export(render_doc, project, confirmation)
                except Exception as exc:  # noqa: BLE001 — never sink the pack
                    export_errors[fmt] = f"{type(exc).__name__}: {exc}"[:180]
                    logger.warning(
                        "package_deliverables: %s export failed for %s (project %s)",
                        fmt,
                        doc_type,
                        project_id,
                        exc_info=True,
                    )
                    continue
                zf.writestr(f"{base}.{fmt}", rendered)
                formats.append(fmt)
            missing_facts, missing_targets = _split_missing(render_doc.missing_facts)
            manifest.append(
                {
                    "doc_type": doc_type,
                    "title": doc.title,
                    "label": label,
                    "version": getattr(doc, "version", None) or "1.0",
                    "verification_status": eff_status,
                    "missing_facts": missing_facts,
                    "missing_targets": missing_targets,
                    "stale": bool(doc.source_hash)
                    and doc.source_hash != current_hash,
                    "created_at": doc.created_at.isoformat(),
                    "confirmation_status": confirmation["status"],
                    "formats": formats,
                    "export_errors": export_errors,
                }
            )
        # Serialize the same manifest returned to the caller, after every export
        # outcome is known. Business metadata belongs in the ZIP, not a header.
        zf.writestr(
            "manifest.json",
            json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
        )
        # index README at zip root
        brand = _brand_color(project)
        lines = [
            f"# {project.name} — 交付文档包",
            "",
            f"> Confidential · 生成日期：{date.today().isoformat()}",
            f"> 数据状态：{confirmation['status']}（{confirmation['detail']}）",
            f"> 客户：{project.customer or '—'} · 行业：{project.industry or '—'}",
            f"> 品牌主色：{brand} · 文档版本：见清单列",
            "",
            "## 文档清单",
            "",
            "| 类型 | 标题 | 版本 | 确认度 | 状态 | 缺失事实 | 文件 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for m in manifest:
            status = "✅ 已核对" if m["verification_status"] == "verified" else "⚠ 待核对"
            missing = "；".join(m["missing_facts"][:4]) if m["missing_facts"] else "—"
            if len(m["missing_facts"]) > 4:
                missing += f" 等 {len(m['missing_facts'])} 项"
            # Only list the formats actually present: a table that says `.pdf`
            # while the file is missing from the ZIP is worse than no table.
            files = " / ".join(f"`docs/{m['doc_type']}.{f}`" for f in m["formats"])
            lines.append(
                f"| {m['label']} | {m['title']} | {m['version']} | {m['confirmation_status']} | {status} | {missing} | "
                f"{files} |"
            )
        if missing_types:
            # Sprint 33: the package no longer fills gaps silently, so it must
            # say plainly what it does not contain. A bundle that quietly ships
            # 3 of 8 documents reads as complete.
            lines += [
                "",
                "## 未包含的文档类型",
                "",
                f"以下 {len(missing_types)} 类尚未生成，**不在本包内**：",
                "",
            ]
            lines += [
                f"- {DOCUMENT_TYPE_LABELS.get(t, t)}（`{t}`）" for t in missing_types
            ]
            lines += [
                "",
                "> 请先生成上述文档后重新打包，以获得完整交付包。",
            ]

        export_failures = [m for m in manifest if m["export_errors"]]
        if export_failures:
            # A bundle that quietly ships 2 of 3 formats per document reads as
            # complete. Say which format is missing, and for which document.
            lines += [
                "",
                "## 导出异常",
                "",
                "以下文档有格式未能生成，包内已省略对应文件（Markdown 正文不受影响）：",
                "",
            ]
            lines += [
                f"- {m['label']}（`docs/{m['doc_type']}`）："
                + "；".join(f"`.{fmt}` — {err}" for fmt, err in m["export_errors"].items())
                for m in export_failures
            ]
            lines += [
                "",
                "> 可用 `.md` 正文先行交付；修复后重新打包即可补齐缺失格式。",
            ]

        lines += [
            "",
            "## 说明",
            "",
            "- 每类文档的实际可用格式见上方文件列；完整机器可读清单见 `manifest.json`；",
            "- Word/WPS 中右键目录 →「更新域」可自动刷新页码；",
            "- 标注「待核对」的文档存在关键事实缺失，请先补齐对应数据后重新生成再交付；",
            "- 标注「草案」的文档基于尚未全部确认的数据生成，交付前请先完成需求确认与澄清闭环；",
            "- 每份文档封面含文档版本、数据状态与生成日期，文末附修订记录；",
            "- 文档包仅供客户内部使用，注意保密。",
        ]
        zf.writestr("README.md", "\n".join(lines))

    return zip_buffer.getvalue(), manifest


def export_document(db: Session, doc_id: str, fmt: str) -> tuple[bytes, str]:
    """Export a document as markdown / docx / pdf / pptx (spec §11.3)."""
    doc = get_document(db, doc_id)
    confirmation = confirmation_summary(db, doc.project_id)
    # Repair F2: 导出时刻叠加当前 Solution 完整性的只读降级——历史 verified
    # 文档在当前方案完整性不足（PARTIAL/UNKNOWN/STALE）时，导出呈现为待核对。
    # _doc_view 是普通对象，绝不写回历史行。
    eff_status, eff_facts, _state = effective_verification_status(
        db, doc.project_id, doc
    )
    if eff_status != doc.verification_status:
        # 只读渲染视图（普通对象），绝不写回历史行；不覆盖 doc 变量避免
        # 后续 ORM 字段读取语义被替换。
        render_doc: Any = _doc_view(
            doc, eff_status, (doc.missing_facts or []) + eff_facts
        )
    else:
        render_doc = doc
    if fmt == "md":
        # B2-03 (P1-02): the single-file export must carry both status
        # dimensions even when the persisted content predates
        # `_inject_doc_status`. Status is rendered at export time from the
        # live DB-backed fields — the DB row is never rewritten.
        block = render_export_status_md(render_doc, confirmation)
        md = _inject_export_status_block(render_doc.content, block)
        return md.encode("utf-8"), "text/markdown; charset=utf-8"
    if fmt == "docx":
        project = db.get(Project, doc.project_id) if doc.project_id else None
        return _export_docx(render_doc, project, confirmation), (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
    if fmt == "pdf":
        project = db.get(Project, doc.project_id) if doc.project_id else None
        return _export_pdf(render_doc, project, confirmation), "application/pdf"
    if fmt == "pptx":
        return _export_pptx(render_doc, confirmation), (
            "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        )
    raise HTTPException(status_code=422, detail="Unsupported export format")



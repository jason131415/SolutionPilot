"""Deterministic Document Center generator (spec §11.3).

MVP generates Markdown only (DOCX/PDF/PPTX deferred to later versions).
"""

from datetime import date

from app.models.document import DOCUMENT_TYPE_LABELS

# 2026-09-16: exported documents must not leak raw English status enums to the
# customer (proposed/confirmed/open). Template-rendered tables use Chinese
# labels; unknown values pass through unchanged.
REQ_STATUS_CN = {"proposed": "待确认", "confirmed": "已确认", "rejected": "已拒绝"}
CLAR_STATUS_CN = {"open": "待回复", "answered": "已回答"}
RISK_SEVERITY_CN = {"critical": "严重", "high": "高", "medium": "中", "low": "低"}
RISK_STATUS_CN = {"open": "未缓解", "mitigated": "已缓解", "closed": "已关闭"}


def _cn(value, mapping) -> str:
    return mapping.get(value, value)


def _fmt(items) -> str:
    if items is None:
        return "—"
    if isinstance(items, list):
        if not items:
            return "—"
        return "\n".join(f"- {i}" for i in items)
    return str(items)


def _li(items) -> str:
    if not items:
        return "—"
    return "\n".join(f"- {i}" for i in items)


def generate_document(project, inputs, requirements, clarifications, risks, blueprint,
                      components, ai_design, review, poc, test_cases, delivery, doc_type: str) -> tuple[str, str]:
    today = date.today().isoformat()
    name = project.name or "未命名项目"
    header = f"# {name}\n\n> {DOCUMENT_TYPE_LABELS[doc_type]} · Confidential\n> 生成日期：{today}\n"

    if doc_type == "requirement_analysis":
        rows = "\n".join(
            f"| {r.code} | {r.title} | {r.priority} | {_cn(r.status, REQ_STATUS_CN)} | {r.confidence or '—'} |"
            for r in requirements
        ) or "| — | 暂无需求 | — | — | — |"
        detail_lines = []
        for r in requirements:
            if r.status == "rejected":
                detail_lines.append(f"- **{r.code} {r.title}**（已明确拒绝，不得列入交付范围）：{r.description or '—'}")
            elif r.description or r.source_quote:
                detail_lines.append(
                    f"- **{r.code} {r.title}**：{r.description or '—'}"
                    + (f"\n  来源引用：{r.source_quote}" if r.source_quote else "")
                )
        detail = "\n".join(detail_lines) if detail_lines else "—"
        return (
            "Requirement Analysis",
            header
            + f"\n## 1. 概览\n\n客户：{project.customer or '—'} · 行业：{project.industry or '—'} · 阶段：{project.stage or '—'}\n\n需求总数 **{len(requirements)}**，已确认 **{sum(1 for r in requirements if r.status == 'confirmed')}**。\n\n## 2. 需求清单\n\n| Code | 需求 | 优先级 | 状态 | 置信度 |\n| --- | --- | --- | --- | --- |\n" + rows + "\n\n## 3. 需求明细与验收指标\n\n" + detail + "\n\n## 4. 来源\n\n" + _li([
                f"{i.title}（{i.source or '—'}）\n  原文要点：{i.content[:500]}"
                for i in inputs
            ]) + "\n",
        )

    if doc_type == "clarification_list":
        rows = "\n".join(
            f"| CL-{n:03d} | {c.question} | {_cn(c.status, CLAR_STATUS_CN)} | {c.answer or '—'} |"
            for n, c in enumerate(sorted(clarifications, key=lambda x: (x.question, getattr(x, 'id', ''))), 1)
        ) or "| — | 暂无澄清问题 | — | — |"
        answered = sum(c.status == "answered" for c in clarifications)
        open_count = len(clarifications) - answered
        return (
            "Clarification List",
            header
            + f"\n## 概览\n\n问题总数：{len(clarifications)} 项；已回答：{answered} 项；待回复：{open_count} 项。\n\n"
            + "## 澄清问题清单\n\n| Code | 问题 | 状态 | 客户回答 |\n| --- | --- | --- | --- |\n"
            + rows
            + "\n\n未回答 **"
            + str(open_count)
            + "** 项，请客户优先回复后冻结需求。\n",
        )

    if doc_type == "solution_proposal":
        comp_rows = "\n".join(
            f"| {c.name} | {c.type} | {c.status} | {c.technology or '—'} | {c.description or c.purpose or '—'} |"
            for c in components
        ) or "| — | — | — | — | — |"
        bp = blueprint
        human_lines = []
        if bp:
            for label, value in (
                ("安全方案（人工确认）", bp.security_approach),
                ("部署方案（需按客户来源校验）", bp.deployment_approach),
                ("AI 方案（人工确认）", bp.ai_approach),
                ("关键假设", "；".join(str(x) for x in bp.key_assumptions) if bp.key_assumptions else None),
            ):
                if value:
                    human_lines.append(f"### {label}\n\n{value}")
            if bp.open_decisions:
                human_lines.append(
                    "### 未决决策（阻塞项）\n\n"
                    + _li([str(x) for x in bp.open_decisions])
                )
        return (
            "Solution Proposal",
            header
            + f"\n## 1. 方案定位\n\n{project.goals or '—'}\n\n## 2. Solution Blueprint\n\n"
            + (bp.solution_overview if bp and bp.solution_overview else "—")
            + "\n\n## 3. 组件清单\n\n| 组件 | 类型 | 状态 | 技术 | 说明 |\n| --- | --- | --- | --- | --- |\n"
            + comp_rows
            + "\n\n## 4. 关键集成\n\n"
            + (_fmt(bp.key_integrations if bp else None))
            + "\n\n## 5. 人工定稿决策\n\n"
            + ("\n\n".join(human_lines) if human_lines else "—")
            + "\n",
        )

    if doc_type == "technical_proposal":
        from app.services.technical_proposal_template import render
        return "Technical Proposal", header + "\n" + render(project, inputs, requirements, blueprint, components, clarifications, ai_design)

    if doc_type == "poc_proposal":
        tc_rows = "\n".join(
            f"| {tc.code} | {tc.scenario} | {tc.metric or '—'} | {tc.target or '—'} | {tc.test_method or '—'} | {getattr(tc, 'target_basis', None) or '人工用例'} | {', '.join(getattr(tc, 'related_requirement_ids', None) or []) or '—'} | {tc.status} |"
            for tc in test_cases
        ) or "| — | 暂无测试用例 | — | — | — | — | — | — |"
        if poc is None:
            body = "\n## PoC 尚未生成\n\n请先在 PoC 页签生成验证设计。\n"
        else:
            body = (
                f"\n## 1. Objective\n\n{poc.objective or '—'}\n\n"
                f"## 2. Scope\n\n{_fmt(poc.scope)}\n\n"
                f"## 3. Out of Scope\n\n{_fmt(poc.out_of_scope)}\n\n"
                f"## 4. Environment\n\n{poc.environment or '—'}\n\n"
                f"## 5. Data\n\n{_fmt(poc.data)}\n\n"
                f"## 6. Users\n\n{_fmt(poc.users)}\n\n"
                f"## 7. Integrations\n\n"
                + "\n".join(f"- {i['name']} — {i.get('purpose','')}（{i.get('scope','')}）" for i in poc.integrations)
                + "\n\n## 8. Test Cases（Acceptance Criteria 为可验证指标）\n\n"
                "| Code | Scenario | Metric | Target | Method | Basis | Requirements | Status |\n| --- | --- | --- | --- | --- | --- | --- | --- |\n"
                + tc_rows
                + f"\n\n## 9. 项目状态\n\n评审：{'存在' if review else '尚未生成'}；评审发现 {len((getattr(review, 'findings', None) or []) if review else [])} 项。"
                + f"澄清：{len(clarifications)} 项，其中未回答 {sum(c.status != 'answered' for c in clarifications)} 项。"
                + f"项目风险登记：{len(risks)} 项，其中未缓解 {sum(r.status == 'open' for r in risks)} 项。\n"
                + "\n"
            )
        return ("PoC Proposal", header + body)

    if doc_type == "implementation_plan":
        if delivery is None:
            body = "\n## Delivery Plan 尚未生成\n\n请先在 Delivery 页签生成交付计划。\n"
        else:
            phase_rows = "\n".join(
                f"### P{p['order']} {p['name']}（{p['duration']}）\n\n{p['description']}\n\n交付物：\n{_li(p['deliverables'])}"
                for p in delivery.phases
            )
            wbs_rows = "\n".join(
                f"| {w['code']} | {w['task']} | P{w['phase']} | {w['owner']} | {w['duration_days']}d | {', '.join(w['depends_on']) or '—'} |"
                for w in delivery.wbs
            )
            body = (
                f"\n## 1. Phases\n\n{phase_rows}\n\n## 2. Milestones\n\n"
                + "\n".join(f"- **{m['name']}**（{m['due_week']}）：{m['criteria']}" for m in delivery.milestones)
                + "\n\n## 3. WBS\n\n| Code | Task | Phase | Owner | Days | Depends On |\n| --- | --- | --- | --- | --- | --- |\n"
                + wbs_rows
                + "\n\n## 4. Resources\n\n"
                + "\n".join(f"- {r['role']} × {r['count']}（{r['allocation']}）：{r['focus']}" for r in delivery.resources)
                + "\n\n## 5. Risks & Assumptions\n\n"
                + "\n".join(f"- **{r['name']}**：{r['impact']} → {r['mitigation']}" for r in delivery.risks)
                + "\n\n"
                + _li(delivery.assumptions)
                + "\n"
            )
        return ("Implementation Plan", header + body)

    if doc_type == "risk_register":
        risk_rows = "\n".join(
            f"| PR-{n:03d} | {r.title} | {_cn(r.severity, RISK_SEVERITY_CN)} | {_cn(r.status, RISK_STATUS_CN)} | {r.description or '—'} |"
            for n, r in enumerate(sorted(risks, key=lambda x: (x.title, getattr(x, 'id', ''))), 1)
        ) or "| — | 暂无风险 | — | — | — |"
        delivery_risks = _li(
            [f"{r['name']}（影响：{r['impact']}；缓解：{r['mitigation']}）" for r in (delivery.risks if delivery else [])]
        )
        return (
            "Risk Register",
            header
            + f"\n## 1. Project Risk Registry（项目风险登记）\n\n项目风险登记总数：{len(risks)} 项；"
            + "；".join(f"{_cn(level, RISK_SEVERITY_CN)}={sum(r.severity == level for r in risks)}" for level in ("critical", "high", "medium", "low"))
            + "；" + "；".join(f"{_cn(status, RISK_STATUS_CN)}={sum(r.status == status for r in risks)}" for status in ("open", "mitigated", "closed"))
            + "。\n\n## 需求与方案风险\n\n| Code | 风险 | 级别 | 状态 | 缓解措施 |\n| --- | --- | --- | --- | --- |\n"
            + risk_rows
            + f"\n\n## 2. Delivery Planner Risks（交付风险，独立统计：{len((delivery.risks if delivery else []) or [])} 项）\n\n"
            + delivery_risks
            + "\n",
        )

    # executive_summary
    overall = review.overall_score if review else None
    confirmed = sum(1 for r in requirements if r.status == "confirmed")
    if review:
        scores = review.scores or {}
        coverage = scores.get("requirement_coverage")
        security = scores.get("security")
        feasibility = scores.get("delivery_feasibility")
        score_parts = [
            f"Requirement Coverage {coverage}" if coverage is not None else "Requirement Coverage —",
            f"Security {security}" if security is not None else "Security —",
            f"Delivery Feasibility {feasibility}" if feasibility is not None else "Delivery Feasibility —",
        ]
        review_line = (
            f"方案评审 **{overall}/100**（" + " / ".join(score_parts) + "）"
        )
    else:
        review_line = "方案评审尚未运行"
    return (
        "Executive Summary",
        header
        + f"\n## 项目概览\n\n{name} 面向客户 {project.customer or '—'}（{project.industry or '—'}），目标：{project.goals or '—'}。\n\n"
        + f"## 关键指标\n\n- 需求：**{len(requirements)}** 条，已确认 **{confirmed}** 条\n"
        + f"- 澄清：**{len(clarifications)}** 条，未回答 **{sum(1 for c in clarifications if c.status != 'answered')}** 条\n"
        + f"- 风险：**{len(risks)}** 条，Critical+High **{sum(1 for r in risks if r.severity in ('critical','high'))}** 条\n"
        + f"- 组件：**{len(components)}** 个 · PoC Test Case：**{len(test_cases)}** 条\n"
        + f"- {review_line}；评审发现 **{len((getattr(review, 'findings', None) or []) if review else [])}** 条\n"
        + f"- 方案蓝图：{'存在' if blueprint else '尚未生成'}；待决事项 **{len((blueprint.open_decisions or []) if blueprint else [])}** 条\n"
        + f"- PoC：{'存在' if poc else '尚未生成'}；Delivery：{'存在' if delivery else '尚未生成'}\n\n## 结论\n\n"
        + (
            "方案整体可进入 PoC 验证阶段；重点先解决评审发现的风险与需求确认缺口。"
            if overall and overall >= 70
            else "建议先补齐需求确认、澄清闭环与关键风险缓解后，再进入 PoC 验证。"
        )
        + "\n",
    )

"""Deterministic Solution Reviewer (spec §10).

Plays an independent Enterprise Architecture Review Board: scores the
solution on requirement coverage / security / delivery feasibility and
produces actionable findings. Independent of the generator services on
purpose (spec §10: Reviewer != Solution Architect).
"""

from app.services.priority_semantics import classify_requirement_semantics


def _clamp(value: float, lo: int = 0, hi: int = 100) -> int:
    return int(max(lo, min(hi, round(value))))


def review_solution(
    project, requirements, clarifications, risks, blueprint, ai_design, components,
    customer_inputs=None,
) -> dict:
    findings: list[dict] = []

    # Bid-scoring preferences remain Review findings, not mandatory coverage
    # misses. Unknown rows stay in coverage rather than being silently waived.
    coverage_requirements = [
        r for r in requirements
        if classify_requirement_semantics(r, customer_inputs or []).kind != "scored_preference"
    ] if customer_inputs else requirements
    total_rq = len(coverage_requirements)
    confirmed = [r for r in coverage_requirements if r.status == "confirmed"]
    proposed = [r for r in coverage_requirements if r.status == "proposed"]
    open_clars = [c for c in clarifications if c.status == "open"]
    critical_risks = [r for r in risks if r.severity == "critical" and r.status == "open"]
    high_risks = [r for r in risks if r.severity == "high" and r.status == "open"]

    # ---- 1. requirement_coverage ------------------------------------------
    coverage = 60.0
    if total_rq:
        coverage += min(25.0, (len(confirmed) / total_rq) * 30.0)
        # component traceability
        if blueprint and components:
            coverage_ids = {r.id for r in coverage_requirements}
            linked = {
                rid
                for c in components
                for rid in (c.related_requirement_ids or [])
                if rid in coverage_ids
            }
            if linked:
                coverage += min(10.0, (len(linked) / total_rq) * 12.0)
        if len(proposed) / total_rq > 0.5:
            findings.append(
                {
                    "severity": "medium",
                    "title": "多数需求尚未确认",
                    "description": (
                        f"{len(proposed)}/{total_rq} 条需求仍为 proposed 状态，"
                        "方案覆盖建立在未确认假设之上。"
                    ),
                    "recommendation": "完成 Requirement Confirm/Reject 流程后再评审（Human Confirmation，spec §9.2）。",
                }
            )
    elif not requirements:
        coverage = 40.0
        findings.append(
            {
                "severity": "high",
                "title": "缺少已提取需求",
                "description": "项目尚未提取任何 Requirement，无法评估需求覆盖。",
                "recommendation": "先在 Requirements 页签执行 Analyze 并确认需求。",
            }
        )
    coverage_score = _clamp(coverage)

    # ---- 2. security -------------------------------------------------------
    security = 55.0
    if ai_design and ai_design.safety_strategy:
        security += 15
    if blueprint and blueprint.security_approach:
        security += 10
    if components and any(c.type == "security" for c in components):
        security += 10
    security -= min(15.0, len(critical_risks) * 8.0)
    sec_open_clars = [
        c for c in open_clars if any(k in c.question for k in ["安全", "权限", "合规", "Security"])
    ]
    security -= len(sec_open_clars) * 4
    security_score = _clamp(security)

    if security_score < 70:
        findings.append(
            {
                "severity": "high" if security_score < 60 else "medium",
                "title": "安全方案需要验证",
                "description": (
                    "安全评分偏低：身份认证 / 权限模型 / 数据合规等假设可能未经验证"
                    "（类似 Unverified SSO Assumption）。"
                ),
                "recommendation": "将未验证安全假设移入 Clarification 向客户确认，并在 PoC 中验证权限与隔离。",
            }
        )

    # ---- 3. delivery_feasibility ------------------------------------------
    feasibility = 60.0
    feasibility -= min(20.0, len(open_clars) * 4.0)
    feasibility -= min(24.0, len(critical_risks) * 8.0 + len(high_risks) * 4.0)
    if blueprint:
        feasibility += 10
    else:
        findings.append(
            {
                "severity": "high",
                "title": "缺少 Solution Blueprint",
                "description": "尚未生成 Solution Blueprint，交付范围与组件不明确。",
                "recommendation": "先在 Solution 页签 Generate Blueprint。",
            }
        )
    if ai_design:
        feasibility += 8
    else:
        findings.append(
            {
                "severity": "medium",
                "title": "缺少 AI Design",
                "description": "AI 技术决策（模型/RAG/Agent）尚未形成，影响工作量评估。",
                "recommendation": "在 AI Design 页签生成决策后再评审。",
            }
        )
    if blueprint and blueprint.deployment_approach:
        feasibility += 6
    feasibility_score = _clamp(feasibility)

    if open_clars:
        findings.append(
            {
                "severity": "high" if len(open_clars) >= 3 else "medium",
                "title": f"{len(open_clars)} 个澄清问题未回答",
                "description": "未回答的 Clarification 会阻塞方案设计与工作量评估。",
                "recommendation": "使用 Ask Customer Mode 向客户收集答案后更新方案。",
            }
        )
    if critical_risks:
        findings.append(
            {
                "severity": "high",
                "title": "存在未缓解的 Critical 风险",
                "description": "；".join(r.title for r in critical_risks[:3]),
                "recommendation": "为每条 Critical 风险制定缓解措施，并在 PoC 中验证。",
            }
        )

    # traceability gap: components without linked requirements
    if blueprint and components:
        untraced = [c for c in components if not (c.related_requirement_ids or [])]
        if untraced:
            findings.append(
                {
                    "severity": "low",
                    "title": "组件缺少需求追溯",
                    "description": f"{len(untraced)} 个组件未关联任何 Requirement（spec §9 traceability）。",
                    "recommendation": "为组件补齐 related requirements，保证每个设计都能回答“解决了哪个需求”。",
                }
            )

    # positive finding when solution is in good shape
    if not findings:
        findings.append(
            {
                "severity": "low",
                "title": "方案可进入 PoC",
                "description": "需求覆盖、安全与交付可行性均达到可验证标准，无高优先级问题。",
                "recommendation": "进入 Sprint 7 PoC Designer，定义可验证的 Acceptance Criteria。",
            }
        )

    # severity ordering high → medium → low
    order = {"high": 0, "medium": 1, "low": 2}
    findings.sort(key=lambda f: order[f["severity"]])

    scores = {
        "requirement_coverage": coverage_score,
        "security": security_score,
        "delivery_feasibility": feasibility_score,
    }
    overall = _clamp(
        coverage_score * 0.4 + security_score * 0.3 + feasibility_score * 0.3
    )

    return {"overall_score": overall, "scores": scores, "findings": findings}

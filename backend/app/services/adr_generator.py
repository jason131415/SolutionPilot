"""Deterministic ADR generator (spec §13.1).

Derives Architecture Decision Records from the AI Design strategies and the
Solution Blueprint technology choices, linking decisions to components.
"""
from __future__ import annotations


def _component_hit(component, keywords: list[str]) -> bool:
    text = " ".join(
        [component.name or "", component.description or "", component.technology or ""]
    )
    lowered = text.lower()
    return any(k.lower() in lowered for k in keywords)


def _link_component(component, keywords: list[str]) -> bool:
    return _component_hit(component, keywords)


def generate_adrs(ai_design, components, blueprint) -> list[dict]:
    """Build ADR drafts from the six AI Design strategies + blueprint choices."""
    adrs: list[dict] = []
    if ai_design is None:
        return adrs

    strategies = [
        ("model", "模型选型", ai_design.model_strategy,
         ["模型", "llm", "本地", "私有", "开源", "embedding", "embed"]),
        ("rag", "RAG 检索策略", ai_design.rag_strategy,
         ["rag", "检索", "索引", "向量", "知识库", "chunk"]),
        ("agent", "Agent 编排策略", ai_design.agent_strategy,
         ["agent", "工作流", "编排", "tool"]),
        ("tool", "工具与集成策略", ai_design.tool_strategy,
         ["tool", "工具", "集成", "sharepoint", "confluence", "erp", "crm", "api"]),
        ("evaluation", "评估策略", ai_design.evaluation_strategy,
         ["评估", "评测", "eval", "指标", "准确率"]),
        ("safety", "安全与合规策略", ai_design.safety_strategy,
         ["安全", "权限", "合规", "审计", "不出域", "私有"]),
    ]

    # blueprint technical choices as one extra ADR
    bp_title = None
    bp_context = None
    if blueprint:
        if blueprint.solution_overview:
            bp_title = "端到端架构与部署形态"
            bp_context = blueprint.solution_overview
            if blueprint.deployment_approach:
                bp_context += f"\n部署：{blueprint.deployment_approach}"
            if blueprint.security_approach:
                bp_context += f"\n安全：{blueprint.security_approach}"
    if bp_title:
        adrs.append(
            {
                "title": bp_title,
                "context": bp_context,
                "decision": blueprint.solution_overview or "",
                "alternatives": ["单机单体", "微服务拆分"],
                "reason": "按 MVP 交付窗口与私有化部署要求选择可运维、可验证的架构形态",
                "impact": ["影响所有组件部署形态", "影响资源规划与运维交接"],
                "keywords": ["架构", "部署", "私有化", "docker", "k8s", "单体"],
            }
        )

    for key, label, strategy, keywords in strategies:
        if not strategy:
            continue
        rationale = ""
        if ai_design.rationale:
            for item in ai_design.rationale:
                if isinstance(item, str) and key in item:
                    rationale = item
                    break
                if isinstance(item, dict) and item.get("decision") == key:
                    rationale = item.get("rationale") or item.get("reason") or ""
                    break
        adrs.append(
            {
                "title": f"{label}决策",
                "context": f"AI Design 能力决策（{key}）要求：{strategy}",
                "decision": strategy,
                "alternatives": ["规则引擎/确定性实现", "不启用该能力"],
                "reason": rationale or f"基于方案目标与约束，确定 {label} 的技术路线",
                "impact": ["影响对应组件的技术选型", "影响 PoC 验证指标与验收方式"],
                "keywords": keywords,
            }
        )

    # link components by keyword
    for adr in adrs:
        adr["related_component_ids"] = [
            c.id for c in components if _component_hit(c, adr["keywords"])
        ]
    return adrs

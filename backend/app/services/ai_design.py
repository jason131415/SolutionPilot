"""Deterministic AI Architecture Design generator (spec §8).

Answers the decision list from §8: LLM / RAG / Agent / Workflow / Fine-tuning,
Tool / MCP, multi-model / local model, plus Model / RAG / Agent / Tool /
Evaluation / Safety strategies — kept separate from the app blueprint.

RC4-B1 P0-Q1 (AI Applicability Gate)
------------------------------------
This generator used to emit a project-level AI design for **every** project: it
appended ``"llm"`` to the capability list unconditionally and always produced
model / RAG / agent / tool / evaluation strategies. A pure data-exchange,
CDC, migration or domestic-substitution procurement therefore received an
LLM/RAG/Agent/Embedding/multi-model design it had never asked for, and Review
correctly flagged the result as out of scope.

The gate now lives in ``app.services.ai_applicability``: the design is produced
only when Requirement / customer-input / project-goal evidence actually asks
for AI capability. Otherwise the persisted design is an explicit N/A —
``capabilities == []`` with every strategy field stating 不适用 and the rationale
carrying the reason, so ``AIDesign.applicable`` (a read-time property) answers
"AI applicable: yes/no" and "why" without a schema change.

Invariant (relied on by ``AIDesign.applicable``): a design is applicable **iff**
it carries at least one capability decision, and N/A designs carry none. Keeping
``llm`` in the applicable branch preserves the §8 requirement that the LLM
decision is always answered, while ``model_strategy`` states explicitly whether
an LLM is actually introduced.
"""

import re

from app.services.ai_applicability import (
    AIApplicability,
    assess_ai_applicability,
    scan_ai_signals,
)

RAG_KEYWORDS = ["问答", "知识", "检索", "搜索", "RAG", "文档", "语料", "向量"]
AGENT_KEYWORDS = ["Agent", "智能体", "编排"]
TOOL_KEYWORDS = ["工具", "调用外部", "API 调用", "插件", "Tool", "函数调用"]
MCP_KEYWORDS = ["MCP", "Model Context Protocol", "协议接入"]
FINE_TUNE_KEYWORDS = ["微调", "Fine-tuning", "专用模型", "私有模型"]
MULTI_KEYWORDS = ["多模型", "多供应商", "可切换"]

# Deployment, model composition and data residency are separate customer facts.
# In particular, "闭源" says nothing about whether the model is a public API.
_HYBRID_MODEL = re.compile(r"开源\s*(?:[+＋/、和与及]|及其)?\s*闭源|开闭源|闭源\s*(?:[+＋/、和与及])\s*开源", re.I)
_PRIVATE_DEPLOYMENT = re.compile(r"私有化部署|私有部署|本地部署|本地模型|离线部署", re.I)
_DATA_NOT_LEAVE_DOMAIN = re.compile(r"数据不出域|数据不得出域|数据留在本地|数据仅在本地", re.I)
_CROSS_BORDER_RESTRICTION = re.compile(r"数据不出境|数据不得出境", re.I)
_EXTERNAL_API_SENSITIVE_RESTRICTION = re.compile(
    r"敏感(?:内容|数据)\s*(?:(?:不得|不能|不应|禁止|不)\s*(?:发送至|发送到|传输至|传输到|进入)|"
    r"(?:不得|不能|不应|禁止)\s*向)\s*外部\s*API",
    re.I,
)
_DOMESTIC_CONTROL = re.compile(r"自主可控|国产化|信创", re.I)
_DOMESTIC_COMPUTE = re.compile(r"国产算力|昇腾|Ascend|昆仑芯|寒武纪|海光|壁仞|平头哥", re.I)

# Capability families whose presence means a generative model decision is real.
_GENERATIVE_FAMILIES = {
    "生成式/大模型",
    "知识问答/检索增强",
    "智能体/编排",
    "自然语言处理",
}

LABELS = {
    "llm": "LLM 大语言模型",
    "rag": "RAG 检索增强",
    "agent": "Agent 智能体",
    "workflow": "Workflow 工作流",
    "fine_tuning": "Fine-tuning 微调",
    "tool": "Tool 工具调用",
    "mcp": "MCP 协议接入",
}

AI_CAPABILITY_ORDER = [
    "llm",
    "rag",
    "agent",
    "workflow",
    "fine_tuning",
    "tool",
    "mcp",
]

# Text used for every strategy field of an N/A design. It must read as an
# explicit disposition (never as a silently empty field) and must not smuggle
# AI/RAG/Agent content back into the project scope.
_NOT_APPLICABLE_FIELDS = {
    "model_strategy": "不适用：本项目未要求 AI 能力，不做模型选型。",
    "rag_strategy": "不适用：本项目未要求知识库问答或检索增强能力，不引入 RAG。",
    "agent_strategy": "不适用：本项目未要求智能体或自主编排能力，不引入 Agent。",
    "tool_strategy": "不适用：本项目未要求模型工具调用能力，不引入 Tool/MCP。",
    "evaluation_strategy": "不适用：本项目未要求 AI 能力，无模型效果评估项。",
    "safety_strategy": "按项目既有的安全与合规要求执行；本设计不涉及 AI 特有的安全策略。",
}


def _corpus(project, requirements, inputs) -> str:
    parts = [project.goals or "", project.background or ""]
    parts.extend(i.content for i in inputs)
    parts.extend(r.title for r in requirements)
    parts.extend(r.description or "" for r in requirements)
    return "\n".join(parts)


def not_applicable_payload(applicability: AIApplicability) -> dict:
    """The persisted shape of a "project does not need AI" decision."""
    return {
        "capabilities": [],
        "model_strategy": _NOT_APPLICABLE_FIELDS["model_strategy"],
        "rag_strategy": _NOT_APPLICABLE_FIELDS["rag_strategy"],
        "agent_strategy": _NOT_APPLICABLE_FIELDS["agent_strategy"],
        "tool_strategy": _NOT_APPLICABLE_FIELDS["tool_strategy"],
        "evaluation_strategy": _NOT_APPLICABLE_FIELDS["evaluation_strategy"],
        "safety_strategy": _NOT_APPLICABLE_FIELDS["safety_strategy"],
        "rationale": [applicability.reason, *applicability.negative_evidence],
    }


def generate_ai_design(project, requirements, inputs, blueprint) -> dict:
    applicability = assess_ai_applicability(project, requirements, inputs)
    if not applicability.applicable:
        # P0-Q1: no AI requirement, no project-level AI design. This is a real
        # disposition, not an empty document.
        return not_applicable_payload(applicability)

    corpus = _corpus(project, requirements, inputs)
    lower = corpus.lower()
    fired_families = {group for group, _ in scan_ai_signals(corpus)}
    generative = bool(fired_families & _GENERATIVE_FAMILIES)

    # ---- capability decisions (spec §8 line 79-81) -------------------------
    capabilities: list[str] = []
    if any(k.lower() in lower for k in RAG_KEYWORDS):
        capabilities.append("rag")
    if any(k.lower() in lower for k in AGENT_KEYWORDS):
        capabilities.append("agent")
        capabilities.append("workflow")
    if any(k.lower() in lower for k in TOOL_KEYWORDS):
        capabilities.append("tool")
    if any(k.lower() in lower for k in MCP_KEYWORDS):
        capabilities.append("mcp")
        if "tool" not in capabilities:  # MCP is a tool protocol → tool implied
            capabilities.append("tool")
    if any(k.lower() in lower for k in FINE_TUNE_KEYWORDS):
        capabilities.append("fine_tuning")
    # The LLM decision is part of every AI design (spec §8); whether an LLM is
    # actually introduced into the solution is stated in model_strategy.
    capabilities.append("llm")
    # dedupe, keep spec order
    capabilities = [c for c in AI_CAPABILITY_ORDER if c in capabilities]

    # ---- Model Strategy (spec §8: multi-model / local model) ---------------
    hybrid = bool(_HYBRID_MODEL.search(corpus))
    private = bool(_PRIVATE_DEPLOYMENT.search(corpus))
    data_not_leave_domain = bool(_DATA_NOT_LEAVE_DOMAIN.search(corpus))
    cross_border_restriction = bool(_CROSS_BORDER_RESTRICTION.search(corpus))
    external_api_sensitive_restriction = bool(_EXTERNAL_API_SENSITIVE_RESTRICTION.search(corpus))
    domestic = bool(_DOMESTIC_CONTROL.search(corpus))
    domestic_compute = bool(_DOMESTIC_COMPUTE.search(corpus))
    has_rag = "rag" in capabilities
    if hybrid:
        model_strategy = (
            "按客户要求采用开源+闭源模型混合部署，按实际应用场景调用；"
            "分别核验模型能力、维护责任、授权与运行环境，闭源模型不等同于公网 SaaS API。"
        )
    elif private:
        model_strategy = "按客户要求采用本地模型/私有部署；模型类型与具体选型需按场景确认。"
    elif data_not_leave_domain:
        model_strategy = "客户要求数据不出域；部署形态和模型选型待确认，候选方案须证明数据流满足该约束。"
    elif generative:
        model_strategy = (
            "模型与部署形态待确认；建议按任务评估模型质量、成本与运行环境，"
            "部署前核对客户约束，再决定本地、私有或服务接入方式。"
        )
    else:
        model_strategy = (
            "不引入大语言模型：需求集中在视觉/预测等专用模型能力，"
            "按任务评估对应领域的专用模型；部署形态待确认。"
        )
    if hybrid and private:
        model_strategy += "客户同时要求私有/本地部署；开源与闭源两类模型均须按该部署约束设计，并保留按场景调用的组合。"
    if hybrid and data_not_leave_domain:
        model_strategy += "客户同时要求数据不出域；两类模型的调用路径均须符合该约束，具体部署方式待确认。"
    elif private and data_not_leave_domain:
        model_strategy += "客户同时要求数据不出域；本地/私有部署的数据流须满足该约束。"
    if cross_border_restriction:
        model_strategy += "客户明确限制数据跨境（数据不得出境）；部署方案须核验跨境数据流，具体部署形态待确认。"
    if external_api_sensitive_restriction:
        model_strategy += "客户限制敏感数据进入外部服务/API；调用路径须确保敏感数据不得进入外部 API，具体部署形态待确认。"
    if domestic:
        model_strategy += "大模型、软件与服务器须满足客户提出的自主可控/国产化要求；具体认定边界待确认。"
    if domestic_compute:
        model_strategy += "国产算力适配须纳入模型选型与推理部署验证，具体芯片兼容性和资源分配待核验。"

    # ---- RAG Strategy ------------------------------------------------------
    if has_rag:
        rag_strategy = (
            "RAG 架构：文档解析（PDF/DOCX/MD/TXT）→ 清洗与切片（按语义块，重叠窗口）→ Embedding 向量化入库 → "
            "混合检索（向量 + 关键词，可加 Rerank 重排）→ LLM 生成并附带来源引用（可溯源到需求编号与客户原文）；"
            "检索质量用命中率与引用准确率评估。"
        )
    else:
        rag_strategy = "不引入 RAG：当前需求不涉及知识库问答；如后续出现文档问答需求再评估。"

    # ---- Agent / Workflow Strategy ----------------------------------------
    if "agent" in capabilities:
        agent_strategy = (
            "Agent 编排：多步骤任务由 Agent 分解执行（计划 → 工具调用 → 结果校验 → 汇总），"
            "关键节点设置 Human-in-the-loop 人工确认与修订；"
            "Agent 输出经结构化 Schema 校验后进入共享方案上下文，不做自由聊天。"
        )
    else:
        agent_strategy = (
            "不引入 Agent：流程采用确定性 Workflow 编排，每步输出结构化结果，"
            "避免不可控的自由推理；后续需要复杂自动化时再升级为 Agent。"
        )

    # ---- Tool / MCP Strategy ----------------------------------------------
    if "tool" in capabilities:
        tool_strategy = (
            "工具调用：工具注册表 + 权限白名单 + 调用审计；"
            + (
                "外部能力通过 MCP（Model Context Protocol）标准协议接入，连接器与鉴权统一在 Tool Service 管理。"
                if "mcp" in capabilities
                else "工具以内部函数/API 形式注册，参数 Schema 校验后执行。"
            )
        )
    else:
        tool_strategy = "不引入外部工具调用：本阶段 AI 能力仅限模型推理与生成，避免工具调用带来的权限与安全面。"

    # ---- Evaluation Strategy (spec §8) ------------------------------------
    if has_rag:
        evaluation_strategy = (
            "分层评估：1) 检索质量——命中率 / 引用准确率 / Top-k 相关性（离线测试集）；"
            "2) 回答质量——准确性 / 完整性 / 引用一致性（人工抽检 + 评分表）；"
            "3) 上线后——用户反馈（有用/无用标记）与每周抽样评审，形成可验证的评估闭环。"
        )
    else:
        evaluation_strategy = (
            "分层评估：1) 模型输出质量——准确率 / 召回率 / 一致性（离线测试集，按任务定义指标）；"
            "2) 上线后——用户反馈与每周抽样评审，形成可验证的评估闭环。"
        )

    # ---- Safety Strategy (spec §8) ----------------------------------------
    if any(k in corpus for k in ["权限", "安全", "合规", "审计"]):
        safety_strategy = (
            "安全与合规：按项目权限要求实施访问控制，评估提示注入防护、输出内容过滤与调用审计；"
            "敏感数据处理和外部服务接入边界待客户确认。"
        )
    else:
        safety_strategy = (
            "基础安全：提示注入防护（指令边界）、输出内容过滤、调用审计日志；"
            "敏感数据处理和外部服务接入边界待客户确认。"
        )
    if data_not_leave_domain:
        safety_strategy += "客户明确要求数据不出域；需验证存储、推理与接口调用的数据流。"
    if cross_border_restriction:
        safety_strategy += "客户明确限制数据跨境（数据不得出境）；需核验跨境传输与处理路径。"
    if external_api_sensitive_restriction:
        safety_strategy = safety_strategy.replace(
            "敏感数据处理和外部服务接入边界待客户确认。",
            "其余敏感数据处理和外部服务接入细节待客户确认。",
        )
        safety_strategy += "客户限制敏感数据进入外部服务/API；需防止敏感数据发送至外部 API。"

    # ---- Rationale (spec §23: why this decision) --------------------------
    rationale = [applicability.reason]
    for cap in capabilities:
        if cap == "rag":
            rqs = [r for r in requirements if any(k in r.title for k in RAG_KEYWORDS)]
            if rqs:
                rationale.append(
                    f"启用 RAG：基于 {', '.join(r.code for r in rqs[:3])}（{rqs[0].title[:40]}）"
                )
    agent_rqs = [r for r in requirements if any(k in r.title for k in AGENT_KEYWORDS)]
    if "agent" in capabilities and agent_rqs:
        rationale.append(f"启用 Agent/Workflow：基于 {agent_rqs[0].code}（{agent_rqs[0].title[:40]}）")
    if hybrid:
        rationale.append("模型策略保留开源+闭源混合部署和按场景调用的客户约束")
    if private:
        rationale.append("部署约束：客户明确提出私有/本地部署")
    if data_not_leave_domain:
        rationale.append("数据驻留约束：客户明确要求数据不出域")
    if cross_border_restriction:
        rationale.append("跨境约束：客户明确限制数据跨境（数据不得出境）")
    if external_api_sensitive_restriction:
        rationale.append("外部服务约束：客户限制敏感数据进入外部服务/API")
    if domestic:
        rationale.append("自主可控/国产化要求来自客户材料；认定边界待确认")
    if domestic_compute:
        rationale.append("国产算力适配来自客户材料；兼容性与资源分配待核验")
    if blueprint and blueprint.ai_approach:
        rationale.append(f"与 Solution Blueprint AI Approach 对齐：{blueprint.ai_approach[:60]}…")

    return {
        "capabilities": capabilities,
        "model_strategy": model_strategy,
        "rag_strategy": rag_strategy,
        "agent_strategy": agent_strategy,
        "tool_strategy": tool_strategy,
        "evaluation_strategy": evaluation_strategy,
        "safety_strategy": safety_strategy,
        "rationale": rationale,
    }


__all__ = [
    "AI_CAPABILITY_ORDER",
    "LABELS",
    "assess_ai_applicability",
    "generate_ai_design",
    "not_applicable_payload",
]

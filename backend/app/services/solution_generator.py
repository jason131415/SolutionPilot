"""Deterministic Solution Blueprint generator (spec §7).

MVP: rule-based, mirrors the output schema of the future Solution Architect
agent so it can be swapped without frontend changes.
"""

from app.services import coverage
from app.services.ai_applicability import assess_ai_applicability
from app.services.delivery_basis import build_deployment_basis, render_deployment_approach
from app.services.integration_scope import DELIVERY_SCOPE, PENDING_CONFIRMATION

KNOWN_SYSTEMS = [
    ("SharePoint", "文档与站点内容同步"),
    ("Confluence", "团队知识库内容接入"),
    ("ERP", "ERP 主数据与业务数据接入"),
    ("CRM", "CRM 客户数据接入"),
    ("Salesforce", "Salesforce 客户与销售数据"),
    ("SAP", "SAP 业务数据接入"),
    ("钉钉", "钉钉组织架构与消息"),
    ("飞书", "飞书文档与组织架构"),
    ("Teams", "Microsoft Teams 协作数据"),
    ("ServiceNow", "ITSM 工单数据"),
    ("Jira", "研发工单数据"),
    ("OA", "OA 审批与流程数据"),
    ("邮件", "邮件系统归档"),
]

TYPE_DESCRIPTIONS = {
    "frontend": "面向用户/管理员的交互界面",
    "backend": "业务 API 与编排层",
    "ai": "AI 能力（检索/生成/智能体）",
    "data": "数据接入、解析与存储",
    "integration": "外部系统集成网关",
    "security": "权限、审计与安全控制",
    "infrastructure": "部署与基础设施",
    "external_system": "外部系统（客户既有）",
}


def _match_systems(corpus: str) -> list[dict]:
    found = []
    for name, purpose in KNOWN_SYSTEMS:
        if name.lower() in corpus.lower():
            found.append({"name": name, "purpose": purpose})
    return found


def _classify_systems(found: list[dict], requirements) -> list[dict]:
    """Deterministic Integration Scope classification (RC4-B1 C1).

    A system named by a *current-project requirement* is a delivery target; a
    system the material merely mentions is not, and becomes
    ``pending_confirmation`` — the safe default ("mentioned, delivery ownership
    undecided"), never ``delivery_scope``. ``existing_context`` is a semantic
    judgement (背景/现状 vs 本期新增) that the rule engine cannot make reliably,
    so it is deliberately not inferred here.
    """
    out: list[dict] = []
    for item in found:
        name = item["name"]
        needle = name.casefold()
        links = [
            r.id
            for r in requirements
            if needle in f"{r.title or ''} {r.description or ''} {r.source_quote or ''}".casefold()
        ]
        out.append(
            {
                "name": name,
                "purpose": item["purpose"],
                "scope": DELIVERY_SCOPE if links else PENDING_CONFIRMATION,
                "related_requirement_ids": links,
            }
        )
    return out


def generate_blueprint(project, requirements, risks, clarifications, inputs) -> dict:
    corpus = "\n".join([i.content for i in inputs] + [r.title for r in requirements])
    rq_text = "\n".join(r.title for r in requirements)

    # Business Goal: project goals first, then business requirements
    business_rqs = [r for r in requirements if r.category == "business"]
    if project.goals and project.goals.strip():
        business_goal = project.goals.strip()
    elif business_rqs:
        business_goal = "；".join(r.title for r in business_rqs)
    else:
        industry = project.industry or "目标行业"
        business_goal = f"为 {industry} 客户建立企业级 AI 解决方案，将非结构化需求转化为可运营的知识/业务能力"

    # Design Principles
    principles = []
    nf_text = " ".join(r.title for r in requirements if r.category == "non_functional")
    if any(k in nf_text for k in ["权限", "安全", "合规", "审计"]):
        principles.append("Security by Design：权限最小化、数据合规与审计优先")
    if any(k in nf_text for k in ["性能", "可用性", "并发"]):
        principles.append("可扩展架构：面向预期并发设计容量与高可用")
    if any(k in corpus for k in ["私有化", "不出域", "本地部署"]):
        principles.append("数据主权：私有化/本地化部署优先，数据不出域")
    if any(k in nf_text for k in ["易用", "响应", "体验"]):
        principles.append("用户体验：追求低延迟响应与简洁交互")
    principles.append("模块化与可演进：组件独立演进、接口稳定")
    principles = list(dict.fromkeys(principles))

    # Solution Overview
    n_req = len(requirements)
    n_components_hint = "知识问答与文档检索" if any(
        k in rq_text for k in ["问答", "知识", "检索"]
    ) else "业务能力平台"
    overview = (
        f"面向「{business_goal[:60]}」构建{n_components_hint}。"
        f"方案覆盖 {n_req} 条已识别需求，"
        "采用模块化组件架构，对外部系统通过集成网关统一接入，"
        "核心能力包括数据接入、AI 问答/编排、权限与审计、管理端界面。"
    )

    # Key Integrations
    #
    # RC4-B1 C1: the list is classified before it is stored. A system that only
    # appears in the material is *not* a delivery target, and when nothing at
    # all is detected the list stays empty — the old
    # ``[{"name": "待确认"}]`` placeholder fabricated a virtual external system
    # that PoC/Delivery then treated as an executable integration (§8.1).
    integrations = _classify_systems(_match_systems(corpus), requirements)
    if not integrations:
        integration_rqs = [r for r in requirements if r.category == "functional" and any(
            k in r.title for k in ["集成", "连接", "对接", "接入"]
        )]
        integrations = [
            {
                "name": r.title[:40],
                "purpose": "需求来源",
                "scope": DELIVERY_SCOPE,
                "related_requirement_ids": [r.id],
            }
            for r in integration_rqs
        ]

    # Security Approach
    if any(k in corpus for k in ["权限", "安全", "合规", "审计", "不出域"]):
        security = (
            "基于角色的访问控制（RBAC）+ 数据不出域（私有化存储）"
            "+ 全链路操作审计日志；权限模型与组织架构对齐，敏感数据加密存储与传输。"
        )
    else:
        security = "基于角色的访问控制（RBAC）与传输/存储加密，按最小权限原则设计。"
    security += "（安全细节将在 Security Approach 评审时确认，spec §7）"

    # Deployment Approach
    deployment = render_deployment_approach(
        build_deployment_basis(inputs, requirements, clarifications)
    )

    # AI Approach
    #
    # RC4-B1 P0-Q1: the previous fallback branch asserted "RAG + 大模型生成" for
    # *every* project whose requirements did not mention 问答/自动化 — so a data
    # exchange procurement was handed a RAG blueprint it never asked for, and
    # Review rightly called it out of scope. The section now reports the gate's
    # verdict: AI content requires AI evidence.
    applicability = assess_ai_applicability(project, requirements, inputs)
    if not applicability.applicable:
        ai_approach = (
            "不适用（N/A）：未在需求、客户材料或项目目标中识别到 AI 能力要求，"
            "本方案不包含 LLM / RAG / Agent / 模型推理等项目级 AI 能力设计。"
        )
    elif any(k in rq_text for k in ["问答", "知识", "检索", "搜索"]):
        ai_approach = (
            "RAG 架构：文档解析（PDF/DOCX/MD）→ 切片与向量化 → 检索增强生成（LLM），"
            "回答附带来源引用；预留 Agent/Workflow 编排与工具调用（MCP）演进。"
        )
    elif any(k in rq_text for k in ["Agent", "智能体", "编排"]):
        ai_approach = "Agent / Workflow 编排：任务分解 + 工具调用，关键节点人工确认。"
    else:
        ai_approach = (
            "AI 能力按需选型：需求涉及 AI 能力，具体模型/RAG/Agent 取舍在 AI Design 阶段决策。"
        )

    # Key Assumptions
    assumptions = []
    for r in requirements:
        if r.assumption:
            assumptions.append(r.assumption)
    assumptions.extend(
        [
            "客户提供各待集成系统的接口文档与测试账号/凭据",
            "知识库文档格式以 PDF / DOCX / Markdown 为主",
            "数据规模与并发量待澄清后确认容量规划",
        ]
    )
    assumptions = list(dict.fromkeys(assumptions))

    # Open Decisions
    decisions = [c.question for c in clarifications if c.status == "open"]
    if not decisions:
        decisions = ["待澄清项确认后更新 Open Decisions"]

    return {
        "business_goal": business_goal,
        "design_principles": principles,
        "solution_overview": overview,
        "key_integrations": integrations,
        "security_approach": security,
        "deployment_approach": deployment,
        "ai_approach": ai_approach,
        "key_assumptions": assumptions,
        "open_decisions": decisions,
    }


def generate_components(project, requirements) -> list[dict]:
    """Build proposed components and link related requirements (spec §9 traceability)."""
    rq_text = "\n".join(r.title for r in requirements)
    # RC4-B1 P0-Q1: an AI component is only proposed when the project's own
    # requirements ask for AI. Bare "数据"/"平台"/"接口" mentions are not AI
    # evidence — a data-exchange programme must not receive a RAG component.
    ai_applicable = assess_ai_applicability(project, requirements, []).applicable

    def ids_with(*keywords: str) -> list[str]:
        return [
            r.id
            for r in requirements
            if any(k in r.title for k in keywords)
        ]

    components: list[dict] = []

    if any(k in rq_text for k in ["知识", "文档", "解析", "语料", "资料", "档案"]):
        components.append(
            {
                "name": "Knowledge Base",
                "type": "data",
                "description": "客户知识文档的统一接入、解析（PDF/DOCX/TXT/MD）与存储。",
                # P0-Q1/Q2: vectorisation / pgvector only belong to the design
                # when the project actually needs AI.
                "responsibility": (
                    "数据接入与解析、切片、向量化入库、权限元数据。"
                    if ai_applicable
                    else "数据接入与解析、结构化存储、权限元数据。"
                ),
                "technology": (
                    "Python / PostgreSQL / pgvector" if ai_applicable else "Python / PostgreSQL"
                ),
                "related_requirement_ids": ids_with("知识", "文档", "数据"),
            }
        )

    if ai_applicable and any(k in rq_text for k in ["问答", "检索", "搜索"]):
        components.append(
            {
                "name": "RAG Engine",
                "type": "ai",
                "description": "检索增强生成问答服务，回答附来源引用。",
                "responsibility": "向量检索、重排、LLM 调用、引用溯源、答案评估。",
                "technology": "LLM API / Embedding / 向量检索",
                "related_requirement_ids": ids_with("问答", "检索", "搜索"),
            }
        )

    if any(k in rq_text for k in ["集成", "连接", "对接", "接入"]):
        components.append(
            {
                "name": "Integration Gateway",
                "type": "integration",
                "description": "外部系统统一接入网关。",
                "responsibility": "连接器管理、接口鉴权、数据同步与错误重试。",
                "technology": "REST / Webhook / 连接器适配器",
                "related_requirement_ids": ids_with("集成", "连接", "对接", "接入"),
            }
        )

    if any(k in rq_text for k in ["权限", "安全", "合规", "审计"]):
        components.append(
            {
                "name": "Permission Service",
                "type": "security",
                "description": "权限、审计与安全控制中心。",
                "responsibility": "RBAC、数据权限隔离、操作审计、合规策略。",
                "technology": "OIDC / RBAC / 审计日志",
                "related_requirement_ids": ids_with("权限", "安全", "合规", "审计"),
            }
        )

    if any(k in rq_text for k in ["界面", "平台", "管理", "查看"]):
        components.append(
            {
                "name": "Web Console",
            "type": "frontend",
            "description": "面向管理员与用户的管理/使用界面。",
            # P0-Q2: "问答交互" is only real for an AI project; a non-AI console
            # must not carry AI interaction copy into the delivery plan.
            "responsibility": (
                "项目工作台、问答交互、内容管理、配置与监控"
                if ai_applicable
                else "管理界面、内容管理、配置与监控"
            ),
            "technology": "Next.js / React",
            "related_requirement_ids": ids_with("界面", "平台", "管理"),
        }
    )

    claimed = {
        rid for c in components for rid in (c["related_requirement_ids"] or [])
    }

    components.append(
        {
            "name": "API Backend",
            "type": "backend",
            "description": "业务 API 与编排层，同时承担未被专项组件认领的技术需求。",
            "responsibility": "领域 API、工作流编排、权限接入、与前端交互；覆盖技术类需求中未被其他组件专项认领的部分。",
            "technology": "Python / FastAPI",
            # P0-Q4: every technical requirement must have an owner once a
            # solution exists. Specific components claim first; whatever is left
            # (functional / non-functional / integration / security / technical
            # constraint) is owned by the platform service layer. Commercial and
            # regulatory constraints are explicitly excluded — they are
            # dispositioned as constraints, never forced into a technical
            # component (§9).
            "related_requirement_ids": [
                r.id
                for r in requirements
                if r.id not in claimed
                and r.category
                in ("functional", "business", "non_functional", "constraint", "integration", "security")
                and not coverage.is_non_component_requirement(
                    f"{r.title or ''} {r.description or ''}", r.category
                )
            ],
        }
    )

    if any(k in rq_text for k in ["私有化", "部署"]):
        components.append(
            {
                "name": "Infrastructure",
                "type": "infrastructure",
                "description": "私有化部署与基础设施。",
                "responsibility": "容器化交付、环境配置、备份恢复与监控告警。",
                "technology": "Docker / Kubernetes / 监控栈",
                "related_requirement_ids": [],
            }
        )

    return components

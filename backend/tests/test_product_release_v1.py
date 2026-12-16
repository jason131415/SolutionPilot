"""Regression tests for productization v1 (general-purpose AI pipeline & exports)."""
from __future__ import annotations

from types import SimpleNamespace

from app.agents.solution_agent import SolutionAgent, SolutionPlan
from app.core.config import Settings
from app.services.documents_export import _export_docx, _export_pdf, parse_md_blocks
from app.services.proposal_diagram import snapshot as diagram_snapshot
from app.services.review_gate import review_verdict
from app.services.solution_semantics import disposition_proof, verify_critical


def test_deepseek_config_defaults_and_alias():
    s = Settings(deepseek_api_key="sk-ds-test", llm_api_key="")
    assert s.llm_api_base == "https://api.deepseek.com"
    assert s.llm_model == "deepseek-chat"
    assert s.llm_api_key == "sk-ds-test"
    assert s.max_upload_bytes == 50 * 1024 * 1024

    s2 = Settings(deepseek_api_key="sk-ds-test", llm_api_key="sk-custom-openai")
    assert s2.llm_api_key == "sk-custom-openai"


def test_solution_prompt_v11_is_general_and_schema_needs_no_sha256():
    agent = SolutionAgent()
    assert agent.prompt_version == "solution/v11"
    prompt = agent._prompt()
    assert "约2亿条" not in prompt
    assert "rsrc:v1:" not in prompt

    plan = SolutionPlan(
        business_goal="构建企业级智能解决方案平台",
        design_principles=["高可用", "可扩展"],
        solution_overview="总体分为接入层、应用层、AI 引擎与数据层。",
        components=[
            {
                "name": "智能问答引擎",
                "type": "ai",
                "purpose": "提供知识库检索与问答",
                "related_requirement_ids": ["RQ-001"],
            }
        ],
        requirement_dispositions=[
            {
                "requirement_id": "RQ-002",
                "disposition": "non_component",
                "content": "提供 7x24 小时响应与驻场支持",
            }
        ],
    )
    assert len(plan.components) == 1
    assert plan.requirement_dispositions[0].requirement_id == "RQ-002"


def test_solution_semantics_does_not_block_general_iso_or_cmmi_rfps():
    assert verify_critical("要求具备 ISO9001 认证，商务加分 3 分", "响应 ISO9001")["state"] == "NOT_APPLICABLE"
    assert verify_critical("要求具备 CMMI5 级认证", "响应 CMMI5")["state"] == "NOT_APPLICABLE"

    req = SimpleNamespace(id="r1", code="RQ-001", title="知识库检索", description="P95 < 2s", source_quote="")
    comp = SimpleNamespace(
        id="c1", name="检索服务", description="向量与关键词混合检索",
        responsibility="满足低延迟检索", purpose="检索", technology="Milvus",
        related_requirement_ids=["r1"],
    )
    bp = SimpleNamespace(solution_overview="总体方案", business_goal="目标")
    proof = disposition_proof([req], bp, [comp])
    assert proof["state"] == "PASS"
    assert proof["covered_count"] == 1
    assert proof["total_count"] == 1


def test_review_gate_respects_explicit_non_blocking_finding():
    blocking, _, _ = review_verdict({
        "title": "客户未提及异地灾备 RPO 指标",
        "description": "建议在澄清阶段确认",
        "blocking": False,
    })
    assert blocking is False

    blocking_true, _, _ = review_verdict({
        "title": "范围冲突",
        "blocking": True,
        "blocking_category": "scope_conflict",
    })
    assert blocking_true is True


def test_docx_and_pdf_export_rich_markdown_xml_chars_and_diagram():
    project = SimpleNamespace(
        id="proj-1", name="企业知识库项目", customer="测试客户", industry="制造", brand_color="#1E40AF"
    )
    components = [
        SimpleNamespace(
            id="c1", name="统一网关", type="backend", purpose="认证与限流",
            technology="FastAPI", status="confirmed", related_requirement_ids=["r1"],
        ),
        SimpleNamespace(
            id="c2", name="RAG 引擎", type="ai", purpose="知识检索问答",
            technology="DeepSeek + pgvector", status="confirmed", related_requirement_ids=["r1"],
        ),
    ]
    reqs = [SimpleNamespace(id="r1", code="RQ-001", title="智能问答")]
    diagram_marker = diagram_snapshot(components, reqs, [], project_id="proj-1")

    md = (
        "# 企业知识库技术方案\n\n"
        f"{diagram_marker}\n\n"
        "## 1. 性能指标\n\n"
        "核心指标：**P95 < 2秒**，覆盖 `R&D` 与售后部门。\n\n"
        "1. 第一阶段：数据治理与向量化\n"
        "2. 第二阶段：PoC 验证与上线\n\n"
        "> 说明：最终硬件规格待客户确认。\n\n"
        "```yaml\nservice: rag-engine\nreplicas: 3\n```\n\n"
        "| 模块 | 职责 |\n| --- | --- |\n| 网关 | 统一认证 & 限流 |\n"
    )
    blocks = parse_md_blocks(md)
    kinds = [k for k, _ in blocks]
    assert "ol" in kinds and "code" in kinds and "quote" in kinds and "table" in kinds

    doc = SimpleNamespace(
        id="doc-1", project_id="proj-1", doc_type="technical_proposal",
        title="企业知识库技术方案", content=md, version="1.0",
        verification_status="verified", created_at=None,
    )
    docx_bytes = _export_docx(doc, project)
    pdf_bytes = _export_pdf(doc, project)
    assert docx_bytes[:2] == b"PK" and len(docx_bytes) > 15000
    assert pdf_bytes[:4] == b"%PDF" and len(pdf_bytes) > 10000

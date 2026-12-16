"""Regression tests for the 2026-09-09 document quality review (D01-D04, D06).

Replays the same controlled scenario as docs/document-review-20260909/quality_probe.py
through the deterministic template path (LLM monkeypatched to fallback) plus a
direct executive-summary fallback call, and asserts the review's acceptance
criteria: confirmed numbers survive, blocking conditions are not dropped, the
human-confirmed plan is not rewritten, and empty scores no longer crash.
"""
import uuid

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.models.clarification import Clarification
from app.models.customer_input import CustomerInput
from app.models.delivery import DeliveryPlan
from app.models.document import DOCUMENT_TYPES
from app.models.poc import PoC, PoCTestCase
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.review import Review
from app.models.risk import Risk
from app.models.solution_blueprint import SolutionBlueprint
from app.models.solution_component import SolutionComponent
from app.services import document_generator


def _seed_controlled_project(client: TestClient) -> str:
    """Same facts as quality_probe.py (海岚制造 controlled scenario), seeded
    through the DB so stable codes / source quotes / statuses are exact."""
    source = {
        "project": {
            "name": f"QualityRegress-{uuid.uuid4().hex[:8]}",
            "customer": "海岚制造（虚构验收客户）",
            "industry": "制造业",
            "goals": "建设内部知识助手",
            "background": "本项目仅为受控PoC，尚未批准全员上线。预算上限48万元。",
        },
        "input": {
            "title": "客户需求确认单V1",
            "source": "customer",
            "type": "text",
            "content": (
                "客户建设内部知识助手，先试点后推广。背景说明：员工需要查询分散的制度和操作资料，"
                "项目团队正在整理资料与目录。\n客户已确认：预算上限48万元；禁止自动回写ERP；"
                "试点只有30人；验收未通过前不得扩展到5000人。"
            ),
        },
        "requirements": [
            {"code": "RQ-001", "title": "知识问答性能", "category": "non_functional",
             "description": "80并发持续30分钟，P95端到端延迟≤2.5秒，失败率≤0.5%。",
             "priority": "P0", "status": "confirmed", "source_quote": "P95端到端延迟≤2.5秒"},
            {"code": "RQ-002", "title": "隔离部署", "category": "security",
             "description": "所有原文、向量、日志留在厂区内网；备份保留35天；审计日志保留180天。",
             "priority": "P0", "status": "confirmed", "source_quote": "备份保留35天"},
            {"code": "RQ-003", "title": "自动回写ERP", "category": "integration",
             "description": "已明确否决，任何文档均不得将写入ERP列为交付范围。",
             "priority": "P1", "status": "rejected", "source_quote": "禁止自动回写ERP"},
            {"code": "RQ-004", "title": "单点登录", "category": "security",
             "description": "使用客户既有ADFS；只能内网访问。",
             "priority": "P0", "status": "confirmed", "source_quote": None},
        ],
        "blueprint": {
            "business_goal": "为员工提供可信的知识检索能力",
            "solution_overview": "人工定稿：仅建设30人只读试点，不承诺全员上线。",
            "design_principles": ["只读优先", "沿用既有基础设施"],
            "key_integrations": [{"name": "SharePoint", "purpose": "只读文档同步"}],
            "security_approach": "人工确认：内网TLS双向认证；密钥每90天轮换；原文禁止外传。",
            "deployment_approach": "人工确认：两台虚拟机加Docker Compose；禁止采用Kubernetes；生产上线需另行审批。",
            "ai_approach": "人工确认：Qwen2.5-7B-Instruct本地推理；不允许自动执行写操作。",
            "key_assumptions": ["GPU暂按1张L4估算，尚未审批，不得写成现有资源。"],
            "open_decisions": ["D-017：离线商业使用授权尚未取得，授权通过前不得验收。"],
            "human_edited": True,
        },
        "component": {
            "name": "只读知识服务", "type": "backend", "description": "提供只读知识检索与问答。",
            "technology": "PostgreSQL 16 + pgvector；禁止Milvus",
            "responsibility": "从SharePoint同步只读文档；不连接ERP写接口。",
            "purpose": "降低员工资料查找时间", "status": "confirmed",
        },
        "poc": {
            "objective": "验证只读知识助手能否达到已确认的检索与隔离标准",
            "scope": ["只读SharePoint知识问答", "30名试点用户"],
            "out_of_scope": ["ERP写入", "全员生产上线", "模型微调"],
            "environment": "2台内网虚拟机，Docker Compose",
            "data": ["200份脱敏文档，不得使用未脱敏生产文件"],
            "users": ["30名试点用户"],
            "integrations": [{"name": "SharePoint", "purpose": "只读同步", "scope": "试点知识库"}],
            "status": "confirmed",
        },
        "delivery": {
            "phases": [{"order": 1, "name": "受控试点", "duration": "6周",
                        "description": "通过授权和验收后再决定推广", "deliverables": ["试点验证报告"]}],
            "milestones": [{"name": "M-01试点验收", "due_week": "第6周",
                            "criteria": "全部强制测试通过且授权取得"}],
            "dependencies": ["D-017商业使用授权通过后才能验收"],
            "resources": [{"role": "客户安全负责人", "count": 1, "allocation": "20%", "focus": "安全验收与签字"}],
            "risks": [], "assumptions": ["上线时间未承诺"], "status": "confirmed",
        },
    }
    with SessionLocal() as db:
        p = Project(**source["project"])
        db.add(p)
        db.commit()
        db.refresh(p)
        pid = p.id
        inp = CustomerInput(project_id=pid, **source["input"])
        db.add(inp)
        db.flush()
        reqs = []
        for spec in source["requirements"]:
            req = Requirement(
                project_id=pid, source_type="customer_input", source_id=inp.id, **spec
            )
            db.add(req)
            reqs.append(req)
        db.flush()
        bp = SolutionBlueprint(project_id=pid, **source["blueprint"])
        db.add(bp)
        db.add(SolutionComponent(
            project_id=pid,
            related_requirement_ids=[r.id for r in reqs if r.status == "confirmed"],
            **source["component"],
        ))
        db.add(Clarification(
            project_id=pid, question="身份认证用什么？", answer="内网ADFS，已确认。",
            priority="high", status="answered",
        ))
        db.add(Risk(project_id=pid, title="GPU采购延期",
                    description="GPU尚未采购，需客户确认资源与交付时间。",
                    severity="high", status="open"))
        poc = PoC(project_id=pid, **source["poc"])
        db.add(poc)
        db.flush()
        for i in range(1, 10):
            critical = i == 9
            db.add(PoCTestCase(
                project_id=pid, poc_id=poc.id, code=f"TC-{i:03d}",
                scenario="强制安全验收" if critical else f"知识检索测试{i}",
                description="使用脱敏验收集",
                metric="越权泄露次数" if critical else "准确率",
                target="0" if critical else "≥85%",
                test_method="红队执行500次跨部门越权查询" if critical else "QA小组双人复核200条样本",
                status="pending",
            ))
        wbs = [
            {
                "code": f"WBS-{i:03d}",
                "task": "授权核验与安全签字" if i == 13 else f"试点实施任务{i}",
                "phase": 1,
                "owner": "客户安全负责人" if i == 13 else "实施工程师",
                "duration_days": 1 if i == 13 else 2,
                "depends_on": [] if i == 1 else [f"WBS-{i-1:03d}"],
            }
            for i in range(1, 14)
        ]
        db.add(DeliveryPlan(project_id=pid, wbs=wbs, **source["delivery"]))
        findings = [
            {"severity": "low", "title": f"文档格式检查{i}", "description": "该格式问题已经处理",
             "recommendation": "无需后续操作", "status": "acknowledged"}
            for i in range(1, 9)
        ]
        findings.append(
            {"severity": "high", "title": "F-009 禁止上线：商业使用授权未取得",
             "description": "离线商业使用授权尚未获批；未满足D-017，不能进入生产验收。",
             "recommendation": "取得授权证明并经客户签字后方可验收", "status": "open"}
        )
        db.add(Review(project_id=pid, overall_score=40,
                      scores={"requirement_coverage": 65, "security": 30, "delivery_feasibility": 25},
                      findings=findings, status="open"))
        db.commit()
    return pid


def _pin_template_path(client: TestClient, monkeypatch) -> None:
    from app.agents.document_agent import DocumentAgent

    monkeypatch.setattr(
        DocumentAgent, "run_document",
        lambda self, db, project_id, task, input_context: ("fallback", "", None),
    )


# ---- D01: requirement body / source quote / background reach the LLM -----


def test_context_carries_requirement_body_source_quote_and_background(client, monkeypatch):
    calls = {}

    def fake_run(self, db, project_id, task, input_context):
        calls["ctx"] = input_context
        return "success", "# 需求分析\n\n## 概览\n\n内容。", None

    from app.agents.document_agent import DocumentAgent

    monkeypatch.setattr(DocumentAgent, "run_document", fake_run)
    pid = _seed_controlled_project(client)
    try:
        client.post(
            f"/api/v1/projects/{pid}/documents/generate", json={"doc_type": "requirement_analysis"}
        )
        ctx = calls["ctx"]
        assert "80并发持续30分钟，P95端到端延迟≤2.5秒，失败率≤0.5%。" in ctx  # RQ-001 description
        assert "P95端到端延迟≤2.5秒" in ctx  # source quote
        assert "预算上限48万元" in ctx  # project.background
        assert "客户已确认：预算上限48万元" in ctx  # full input (not truncated to 300)
        assert "【已明确拒绝】不得写入交付范围" in ctx  # rejected item stays excluded
        assert "内网ADFS，已确认。" in ctx  # answered clarification flagged answered
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- D02: blocking findings / full test cases / open decisions ------------


def test_context_keeps_ninth_finding_all_tcs_and_open_decisions(client, monkeypatch):
    calls = {}

    def fake_run(self, db, project_id, task, input_context):
        calls["ctx"] = input_context
        return "success", "# PoC\n\n内容。", None

    from app.agents.document_agent import DocumentAgent

    monkeypatch.setattr(DocumentAgent, "run_document", fake_run)
    pid = _seed_controlled_project(client)
    try:
        client.post(
            f"/api/v1/projects/{pid}/documents/generate", json={"doc_type": "poc_proposal"}
        )
        ctx = calls["ctx"]
        assert "F-009 禁止上线：商业使用授权未取得" in ctx  # finding #9 preserved
        assert "【阻塞条件】未关闭前不得验收。" in ctx
        assert "TC-009" in ctx and "红队执行500次跨部门越权查询" in ctx  # full test cases
        assert "D-017：离线商业使用授权尚未取得" in ctx  # open decisions
        assert "TC-001" in ctx  # first case still present
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- D03: human-confirmed plan and full WBS ---------------------------------


def test_context_locks_human_plan_and_full_wbs(client, monkeypatch):
    calls = {}

    def fake_run(self, db, project_id, task, input_context):
        calls["ctx"] = input_context
        return "success", "# 实施计划\n\n内容。", None

    from app.agents.document_agent import DocumentAgent

    monkeypatch.setattr(DocumentAgent, "run_document", fake_run)
    pid = _seed_controlled_project(client)
    try:
        client.post(
            f"/api/v1/projects/{pid}/documents/generate", json={"doc_type": "implementation_plan"}
        )
        ctx = calls["ctx"]
        assert "Qwen2.5-7B-Instruct本地推理" in ctx  # human AI choice
        assert "两台虚拟机加Docker Compose" in ctx  # human deployment choice
        assert "内网TLS双向认证" in ctx  # human security choice
        assert "WBS-013" in ctx and "授权核验与安全签字" in ctx  # full 13-item WBS
        assert "6周" in ctx  # original 6-week plan
        assert "M-01试点验收" in ctx  # original milestone
        assert "【人工已定稿】" in ctx  # protection marker
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- D04: verification metadata, missing facts, stale detection -----------


def test_generated_document_has_verification_metadata_and_stale_flag(client, monkeypatch):
    _pin_template_path(client, monkeypatch)
    pid = _seed_controlled_project(client)
    try:
        doc = client.post(
            f"/api/v1/projects/{pid}/documents/generate", json={"doc_type": "requirement_analysis"}
        ).json()
        assert doc["source_hash"]
        assert doc["verification_status"] in ("verified", "needs_review")
        assert isinstance(doc["missing_facts"], list)
        listed = client.get(f"/api/v1/projects/{pid}/documents").json()
        assert listed[0]["stale"] is False

        # mutate a fact -> document becomes stale
        with SessionLocal() as db:
            db.add(Requirement(
                project_id=pid, code="RQ-099", category="functional", title="新需求",
                priority="P2", status="proposed", description="新加入的需求。",
            ))
            db.commit()
        listed = client.get(f"/api/v1/projects/{pid}/documents").json()
        assert listed[0]["stale"] is True
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_controlled_scenario_template_outputs_blocking_facts(client, monkeypatch):
    """Template fallback path must also render the acceptance-critical facts."""
    _pin_template_path(client, monkeypatch)
    pid = _seed_controlled_project(client)
    try:
        docs = {}
        for doc_type in DOCUMENT_TYPES:
            resp = client.post(
                f"/api/v1/projects/{pid}/documents/generate", json={"doc_type": doc_type}
            )
            assert resp.status_code == 201, f"{doc_type}: {resp.text}"
            docs[doc_type] = resp.json()["content"]

        ra = docs["requirement_analysis"]
        assert "80并发持续30分钟" in ra and "≤2.5秒" in ra  # D01 numbers survive
        assert "预算上限48万元" in ra or "48万元" in ra
        assert "RQ-003" in ra and "已明确拒绝" in ra  # rejected item shown, not committed
        assert "备份保留35天" in ra

        sp = docs["solution_proposal"]
        assert "Qwen2.5-7B-Instruct" in sp or "本地推理" in sp  # D03 human AI choice
        assert "D-017" in sp  # open decision surfaced
        assert "pgvector" in sp  # component technology

        pp = docs["poc_proposal"]
        assert "TC-009" in pp and "越权泄露次数" in pp and "红队执行500次" in pp  # D02 forced case

        ip = docs["implementation_plan"]
        assert "WBS-013" in ip and "授权核验与安全签字" in ip  # D03 full WBS
        assert "6周" in ip  # 6-week plan preserved
        assert "M-01试点验收" in ip

        rs = docs["risk_register"]
        assert "GPU采购延期" in rs

        es = docs["executive_summary"]
        assert "40/100" in es  # scores rendered (full dict path)
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- D06: empty scores must not crash the fallback -------------------------


def test_executive_summary_fallback_with_empty_scores_does_not_crash():
    class _R:
        overall_score = 40
        scores = {}

    class _P:
        name = "测试项目"
        customer = "客户A"
        industry = "制造"
        goals = "目标"

    title, content = document_generator.generate_document(
        _P(), [], [], [], [], None, [], None, _R(), None, [], None, "executive_summary"
    )
    assert "40/100" in content
    assert "Requirement Coverage —" in content  # missing dimension shown as —
    assert "Security —" in content


def test_executive_summary_fallback_with_no_review():
    class _P:
        name = "测试项目"
        customer = "客户A"
        industry = "制造"
        goals = "目标"

    _, content = document_generator.generate_document(
        _P(), [], [], [], [], None, [], None, None, None, [], None, "executive_summary"
    )
    assert "方案评审尚未运行" in content


def test_parse_md_blocks_tables_and_heading_once():
    from app.services.documents import parse_md_blocks

    md = (
        "# 标题\n\n"
        "## 表格节\n\n"
        "| Code | 值 |\n"
        "| --- | --- |\n"
        "| RQ-001 | 2.5秒 |\n\n"
        "- 项目A\n- 项目B\n"
    )
    blocks = parse_md_blocks(md)
    kinds = [b[0] for b in blocks]
    assert "h1" in kinds and "h2" in kinds and "table" in kinds and "ul" in kinds
    table = next(b[1] for b in blocks if b[0] == "table")
    assert table["headers"] == ["Code", "值"]
    assert table["rows"] == [["RQ-001", "2.5秒"]]


# ---- D04 calibration: narrative docs must not be permanently flagged -------


def test_quality_check_narrative_docs_do_not_flag_proposed_codes():
    """Calibration: narrative docs are not required to enumerate every
    proposed requirement code, but must preserve confirmed P0 numbers;
    the requirement inventory still requires full code coverage."""
    from types import SimpleNamespace

    from app.services.documents import _quality_check

    req = SimpleNamespace(
        code="RQ-001",
        status="proposed",
        priority="P0",
        description="80并发持续30分钟，P95端到端延迟≤2.5秒。",
        source_quote="P95端到端延迟≤2.5秒",
    )
    # narrative doc: proposed code absence is not a defect
    ok, missing = _quality_check(
        "executive_summary", "摘要正文不引用任何需求编号。", [req], None, None, [], None, None, []
    )
    assert ok, missing

    # confirmed P0 numbers must survive even in narrative docs
    req.status = "confirmed"
    ok, missing = _quality_check(
        "executive_summary", "摘要正文不引用任何需求编号。", [req], None, None, [], None, None, []
    )
    assert not ok
    assert any("数值" in m for m in missing)

    # the inventory document still requires every non-rejected code
    req.status = "proposed"
    ok, missing = _quality_check(
        "requirement_analysis", "正文缺少需求编号。", [req], None, None, [], None, None, []
    )
    assert any("编号缺失" in m for m in missing)


def test_quality_check_tc_range_and_milestone_split_no_false_positive():
    """Range notation (TC-001 ~ TC-008) and table-split milestone names
    (| M-01 | 试点验收 |) must not produce false needs_review."""
    from types import SimpleNamespace

    from app.services.documents import _quality_check

    tcs = [
        SimpleNamespace(code=f"TC-{i:03d}", target="≥85%" if i < 9 else "0")
        for i in range(1, 10)
    ]
    poc_content = (
        "| TC-001 ~ TC-008 | 知识检索 | 准确率 | ≥85% |\n"
        "| TC-009 | 强制安全 | 越权泄露次数 | 0 |\n"
    )
    ok, missing = _quality_check("poc_proposal", poc_content, [], None, None, tcs, None, None, [])
    assert ok, missing

    delivery = SimpleNamespace(
        milestones=[{"name": "M-01试点验收"}],
        wbs=[{"code": "WBS-001"}],
        phases=[{"duration": "6周"}],
    )
    plan_content = "| M-01 | 试点验收 | 第6周 |\nWBS-001 试点任务\n阶段为6周。"
    ok, missing = _quality_check(
        "implementation_plan", plan_content, [], None, None, [], delivery, None, []
    )
    assert ok, missing


def test_quality_check_tc_metric_name_with_whitespace_no_false_positive():
    """A metric name with internal whitespace ("P95 响应时间") must still match
    the compacted document text (compact strips ALL whitespace) — regression
    for the deterministic TC-003 '指标缺失' on enterprise projects."""
    from types import SimpleNamespace

    from app.services.documents import _quality_check

    tcs = [SimpleNamespace(code="TC-003", metric="P95 响应时间", target="≤ 5 秒")]
    content = (
        "| TC-003 | 问答响应性能 | P95 响应时间 | ≤ 5 秒 | 性能脚本压测 | pending |\n"
        "**TC-003 问答响应性能**：P95 响应时间 ≤ 5 秒。"
    )
    ok, missing = _quality_check("poc_proposal", content, [], None, None, tcs, None, None, [])
    assert ok, missing

    # whitespace normalization must not blind the direction/value check:
    # the same metric carrying a different value is still a conflict.
    tcs_bad = [SimpleNamespace(code="TC-003", metric="P95 响应时间", target="≤ 2 秒")]
    ok, missing = _quality_check("poc_proposal", content, [], None, None, tcs_bad, None, None, [])
    facts = [x.get("fact", str(x)) if isinstance(x, dict) else str(x) for x in missing]
    assert not ok and any("冲突" in f for f in facts), facts


def test_fragment_hits_survives_markdown_bold_and_connectors():
    """The exact human-confirmed fragments from the controlled scenario must
    match real LLM prose that uses Markdown bold, connector variations and
    sentence reordering (regression for the false positives found in the
    second quality_probe run)."""
    from app.services.documents import _fragment_hits

    cases = [
        (
            "人工确认：内网TLS双向认证；密钥每90天轮换；原文禁止外传。",
            "内网 **TLS 双向认证**，确保服务间通信身份可信。密钥**每 90 天轮换**一次。"
            "**原文禁止外传**，任何场景下不得将知识库原文导出至厂区外。",
        ),
        (
            "人工确认：两台虚拟机加Docker Compose；禁止采用Kubernetes；生产上线需另行审批。",
            "**两台虚拟机 + Docker Compose** 方式部署。**禁止使用 Kubernetes**；"
            "如需生产上线，须另行审批。",
        ),
        (
            "人工确认：Qwen2.5-7B-Instruct本地推理；不允许自动执行写操作。",
            "**模型选型**：Qwen2.5-7B-Instruct，采用**本地推理**方式部署。"
            "**运行约束**：**不允许自动执行写操作**，仅响应知识检索类查询。",
        ),
        (
            "人工定稿：仅建设30人只读试点，不承诺全员上线。",
            "仅建设 **30 人只读试点**，不承诺全员上线。",
        ),
    ]
    for fragment, content in cases:
        # mirror _quality_check's compact: strip whitespace and markdown markers
        import re

        compact = re.sub(r"\s+", "", re.sub(r"[*_`#>|]+", "", content))
        assert _fragment_hits(compact, fragment), fragment


def test_risk_register_not_flagged_for_requirement_metrics():
    """The risk register's acceptance scope is open high risks / blocking
    conditions, not restating every confirmed requirement metric; a register
    that names the blocking items must be verified even without repeating
    80并发/35天."""
    from types import SimpleNamespace

    from app.services.documents import _quality_check

    reqs = [
        SimpleNamespace(
            code="RQ-001", status="confirmed", priority="P0",
            description="80并发持续30分钟，P95端到端延迟≤2.5秒，失败率≤0.5%。",
            source_quote="P95端到端延迟≤2.5秒",
        ),
        SimpleNamespace(
            code="RQ-002", status="confirmed", priority="P0",
            description="隔离部署，原文留内网，备份35天，审计180天。",
            source_quote="原文不得出域",
        ),
    ]
    risks = [
        SimpleNamespace(status="open", severity="high", title="F-009 商业使用授权未取得"),
        SimpleNamespace(status="open", severity="high", title="GPU 采购延期"),
    ]
    content = (
        "## 风险登记册\n"
        "- [F-009 商业使用授权未取得]：授权通过前不得验收（D-017）。\n"
        "- GPU 采购延期：暂按 1 张 L4 估算，尚未采购与审批。\n"
    )
    ok, missing = _quality_check("risk_register", content, reqs, None, None, [], None, None, risks)
    assert ok, missing

def test_quality_check_detailed_targets_route_missing_facts():
    """Sprint 20-followup: structured missing facts carry the workspace tab
    that holds the data, so the UI can jump instead of guessing."""
    from types import SimpleNamespace

    from app.services.documents import _quality_check_detailed

    req = SimpleNamespace(
        code="RQ-001",
        status="confirmed",
        priority="P0",
        description="80并发持续30分钟，P95端到端延迟≤2.5秒。",
        source_quote=None,
    )
    ok, facts, targets = _quality_check_detailed(
        "requirement_analysis", "正文缺少需求编号与指标。", [req], None, None, [], None, None, []
    )
    assert not ok
    assert len(facts) == len(targets)
    assert all(t == "requirements" for t in targets), targets

    # risk-register unsourced period maps to requirements (source side)
    ok, facts, targets = _quality_check_detailed(
        "risk_register", "试运行周期 2 个月。", [], None, None, [], None, None, []
    )
    assert not ok
    assert any(t == "requirements" for t in targets), targets


# ---- R01 calibration: sentence-fragment metric names must not misfire -------


def test_quality_check_metric_paraphrase_is_not_a_false_positive():
    """RQ-001 实测误报（大型企业案例，多份文档触发）。

    源描述「知识库需覆盖约1000份资料」被 `_extract_metrics` 截出的“指标名”
    是句子片段「知识库需覆盖约」，而文档改写为「项目资料约1000份」——
    值+单位仍在场，属于换说法而非缺失。修复后：值+单位在场即视为已覆盖，
    但数值真丢、或方向写反，仍必须报出。
    """
    from types import SimpleNamespace

    from app.services.documents import _quality_check

    req = SimpleNamespace(
        code="RQ-001",
        status="confirmed",
        priority="P0",
        description="知识库需覆盖约1000份资料，支持增量更新。",
        source_quote="将分散的资料统一沉淀，支持检索问答",
    )
    # 1) 换说法但保留 1000份 → 不得判缺失（本次修复的正是这条）
    ok, missing = _quality_check(
        "requirement_analysis",
        "RQ-001 将分散的资料统一沉淀，支持检索问答。项目资料约1000份，支持增量更新。",
        [req], None, None, [], None, None, [],
    )
    assert ok, missing

    # 2) 文档真丢了数值 → 仍报缺失
    ok, missing = _quality_check(
        "requirement_analysis",
        "RQ-001 将分散的资料统一沉淀，支持检索问答。资料规模待客户确认。",
        [req], None, None, [], None, None, [],
    )
    assert not ok
    assert any("缺失" in m for m in missing), missing

    # 3) 值在场但方向写反 → 仍报（豁免不得掩盖真实冲突）
    req2 = SimpleNamespace(
        code="RQ-002",
        status="confirmed",
        priority="P0",
        description="检索响应 P95 ≤2.5秒。",
        source_quote="坐席检索需足够快",
    )
    ok, missing = _quality_check(
        "requirement_analysis",
        "RQ-002 坐席检索需足够快。系统响应 P95 ≥2.5秒，慢于目标要求。",
        [req2], None, None, [], None, None, [],
    )
    assert not ok, "方向冲突必须仍然报出"


# ---- 2026-09-16: deterministic completion of uncovered requirement details --


def test_inject_requirement_details_completes_coverage():
    """LLM 正文把指标/来源摘要掉时，确定性补录需求原文（大型企业案例实测路径：
    上下文已给全文+「禁止改写」，模型仍丢数字，用户在界面上无处可补）。"""
    from types import SimpleNamespace

    from app.services.documents import (
        _inject_requirement_details,
        _quality_check,
    )

    req = SimpleNamespace(
        code="RQ-001",
        status="confirmed",
        priority="P0",
        description="知识库需覆盖约1000份资料，支持增量更新。",
        source_quote="将分散的产品资料统一沉淀，支持内部检索与问答",
    )
    body = "# 方案\n\n> 生成日期：2026-09-16\n\n本方案构建知识库平台，资料统一沉淀。\n"

    # 1) 覆盖不足 → 补录原文，且补录后该文档通过核验
    fixed = _inject_requirement_details(body, [req], "solution_proposal")
    assert "需求原文补录" in fixed
    assert "知识库需覆盖约1000份资料" in fixed
    # narrative 只补数值，不附来源引用（引用是需求清单文档的职责）
    assert "来源引用：" not in fixed
    ok, missing = _quality_check(
        "solution_proposal", fixed, [req], None, None, [], None, None, []
    )
    assert ok, missing

    # 2) 幂等：重复注入不得累积
    assert _inject_requirement_details(fixed, [req], "solution_proposal").count("需求原文补录") == 1

    # 3) 正文已完整覆盖 → 不追加
    covered = (
        body
        + "\n本项目知识库需覆盖约1000份资料。来源引用：将分散的产品资料统一沉淀，支持内部检索与问答。\n"
    )
    assert "需求原文补录" not in _inject_requirement_details(
        covered, [req], "solution_proposal"
    )

    # 4) 已拒绝的需求不得补录进交付件
    req.status = "rejected"
    assert "需求原文补录" not in _inject_requirement_details(
        body, [req], "solution_proposal"
    )


def test_inject_requirement_details_scope_matches_checker():
    """补录范围必须与校验器逐类型对齐——否则方案类文档会贴进整份需求表
    （2026-09-16 首次实现实测：solution_proposal 被补了 14 条）。"""
    from types import SimpleNamespace

    from app.services.documents import _inject_requirement_details

    p0 = SimpleNamespace(
        code="RQ-001", status="confirmed", priority="P0",
        description="知识库需覆盖约1000份资料。",
        source_quote="统一沉淀产品资料与话术",
    )
    p1 = SimpleNamespace(
        code="RQ-015", status="confirmed", priority="P1",
        description="首批需支持约100个并发用户。",
        source_quote="高峰在线估算预留余量",
    )
    body = "# 方案\n\n> 生成日期：2026-09-16\n\n正文。\n"

    # narrative：只补已确认 P0 的数值，且不附来源引用
    out = _inject_requirement_details(body, [p0, p1], "solution_proposal")
    assert "RQ-001" in out and "RQ-015" not in out
    assert "来源引用：" not in out

    # 需求清单：P1 也要补，且带来源引用
    out = _inject_requirement_details(body, [p0, p1], "requirement_analysis")
    assert "RQ-001" in out and "RQ-015" in out
    assert "来源引用：" in out

    # 风险登记等：校验器不检查需求指标 → 完全不动
    assert _inject_requirement_details(body, [p0, p1], "risk_register") == body
    assert _inject_requirement_details(body, [p0, p1], "clarification_list") == body

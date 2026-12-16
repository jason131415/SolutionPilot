"""R01-R05 regression tests for codex document-reacceptance-20260909.

Run: pytest tests/test_document_reacceptance.py -q
"""
from types import SimpleNamespace as N


def _req(desc, title="", code="RQ-001"):
    return N(
        code=code, status="confirmed", priority="P0", source_quote=None,
        description=desc, title=title, category="", source_type=None, source_id=None,
    )


def _quality(doc_type, content, reqs, tcs=None, delivery=None, poc=None, risks=None, blueprint=None):
    from app.services.documents import _quality_check

    return _quality_check(
        doc_type, content, reqs, None, poc, tcs or [], delivery, blueprint, risks or []
    )


def test_r01_reversed_inequality_is_flagged():
    """A doc that flips '≤2.5秒' into '≥2.5秒' must be needs_review."""
    req = _req("80并发持续30分钟，P95端到端延迟≤2.5秒，失败率≤0.5%。")
    bad = "80并发持续30分钟，P95端到端延迟≥2.5秒，失败率≥0.5%。"
    ok, missing = _quality("technical_proposal", bad, [req])
    assert not ok
    assert any("方向/数值冲突" in m for m in missing), missing


def test_r01_zero_target_allowance_is_flagged():
    """A zero-leak target must not coexist with an allowance clause."""
    tc = N(code="TC-009", metric="越权泄露次数", target="0", status="pending")
    bad = "TC-009 强制安全验收：执行500次跨部门查询，允许越权泄露5次。"
    ok, missing = _quality("poc_proposal", bad, [], tcs=[tc])
    assert not ok
    assert any("允许泄露" in m for m in missing), missing


def test_r01_direction_variants_no_false_positive():
    """不超过/小于/≤ phrasings and reworded layouts must stay verified."""
    req = _req("80并发持续30分钟，P95端到端延迟≤2.5秒，失败率≤0.5%。")
    for content in [
        "80并发持续30分钟，P95端到端延迟不超过2.5秒，失败率≤0.5%。",
        "80 并发持续 30 分钟，P95 端到端延迟 ≤ 2.5 秒，失败率不超过 0.5%。",
        "80并发持续30分钟，P95端到端延迟小于2.5秒，失败率低于0.5%。",
    ]:
        ok, missing = _quality("technical_proposal", content, [req])
        assert ok, (content, missing)


def test_r01_metric_value_change_is_flagged():
    """Rewriting ≤2.5秒 into ≤3秒 must be caught as a value conflict."""
    req = _req("80并发持续30分钟，P95端到端延迟≤2.5秒，失败率≤0.5%。")
    ok, missing = _quality(
        "technical_proposal",
        "80并发持续30分钟，P95端到端延迟不超过3秒，失败率≤0.5%。",
        [req],
    )
    assert not ok
    assert any("3秒" in m for m in missing), missing


def test_r03_poc_data_limit_must_survive():
    """PoC data restrictions ('200份脱敏文档，不得使用未脱敏生产文件') must
    appear in the proposal; omitting them is needs_review."""
    poc = N(
        objective="验证检索质量", scope=["知识检索"], out_of_scope=["训练"],
        environment="", data=["200份脱敏文档，不得使用未脱敏生产文件"],
        users=[], integrations=[], status="proposed",
    )
    missing_doc = "## PoC 验证方案\n- 目标：验证检索质量\n- 范围：知识检索\n- 用例：TC-001\n"
    ok, missing = _quality("poc_proposal", missing_doc, [], poc=poc)
    assert not ok
    assert any("数据使用限制" in m for m in missing), missing

    full_doc = (
        "## PoC 验证方案\n- 目标：验证检索质量\n- 范围：知识检索\n"
        "- 数据：使用 200 份脱敏文档，不得使用未脱敏生产文件\n- 用例：TC-001\n"
    )
    ok, missing = _quality("poc_proposal", full_doc, [], poc=poc)
    assert ok, missing


def test_r03_risk_unsourced_period_is_flagged():
    """A risk trigger with a period that has no source ('前3周') must be
    needs_review; a plan-anchored '第6周' milestone must not be flagged."""
    risks = [
        N(status="open", severity="high", title="GPU 采购延期", description=""),
        N(status="open", severity="high", title="商业许可未取得", description=""),
    ]
    delivery = N(
        status="", phases=[{"order": 1, "name": "PoC", "duration": "6周", "description": ""}],
        milestones=[{"name": "试点验收", "due_week": "第6周", "criteria": ""}],
        wbs=[], dependencies=[], resources=[], risks=[], assumptions=[],
    )
    unsourced = (
        "## 风险登记册\n"
        "- GPU 采购延期：触发条件为未能在 P1 阶段前 3 周完成采购与交付。\n"
        "- 商业许可未取得：阻塞验收。\n"
    )
    ok, missing = _quality("risk_register", unsourced, [], delivery=delivery, risks=risks)
    assert not ok
    assert any("无来源期限「3周」" in m for m in missing), missing

    sourced = (
        "## 风险登记册\n"
        "- GPU 采购延期：第6周前完成采购与交付。\n"
        "- 商业许可未取得：阻塞验收。\n"
    )
    ok, missing = _quality("risk_register", sourced, [], delivery=delivery, risks=risks)
    assert ok, missing


def test_r03_traceability_coverage_is_checked():
    """Accuracy test cases mapped onto a latency requirement must be flagged as
    '需补充对应测试'; security-to-security mapping stays verified."""
    reqs = [
        _req("80并发持续30分钟，P95端到端延迟≤2.5秒。", title="端到端性能", code="RQ-001"),
        _req(
            "隔离部署，原文留内网，备份35天，审计180天。",
            title="数据安全", code="RQ-002",
        ),
    ]
    tcs = [
        N(code="TC-001", metric="知识检索准确率", target="≥85%",
          scenario="检索", description="", status="pending"),
        N(code="TC-008", metric="知识检索准确率", target="≥85%",
          scenario="检索", description="", status="pending"),
        N(code="TC-009", metric="越权泄露次数", target="0",
          scenario="强制安全", description="", status="pending"),
    ]
    bad = (
        "## 需求追溯矩阵\n"
        "| 需求 | 测试用例 | 说明 |\n"
        "| RQ-001 | TC-001 ~ TC-008 | 知识检索准确率≥85% |\n"
        "| RQ-002 | TC-009 | 强制安全验收 |\n"
    )
    ok, missing = _quality("requirement_analysis", bad, reqs, tcs=tcs)
    assert not ok
    assert any("RQ-001" in m and "需补充对应测试" in m for m in missing), missing

    good = (
        "## 需求清单\n"
        "- RQ-001 [性能/P0] 端到端性能：80并发持续30分钟，P95端到端延迟≤2.5秒。\n"
        "- RQ-002 [安全/P0] 数据安全：隔离部署，原文留内网，备份35天，审计180天。\n"
        "## 需求追溯矩阵\n"
        "| 需求 | 测试用例 | 说明 |\n"
        "| RQ-002 | TC-009 | 强制安全验收 |\n"
    )
    ok, missing = _quality("requirement_analysis", good, reqs, tcs=tcs)
    assert ok, missing


def test_r04_pptx_preserves_long_tail_and_list():
    """R04: long paragraphs keep their trailing conditions; a bullet list
    followed by a short conclusion must not overwrite earlier items."""
    from io import BytesIO

    from pptx import Presentation

    from app.services.documents import _export_pptx

    text = "原始技术说明。" * 20 + "关键尾部条件：商业许可未获批，不得验收。"
    doc = N(title="导出边界", content="# 导出边界\n\n## 正文\n\n" + text)
    prs = Presentation(BytesIO(_export_pptx(doc)))
    ppttext = "\n".join(sh.text for sl in prs.slides for sh in sl.shapes if sh.has_text_frame)
    assert "关键尾部条件：商业许可未获批，不得验收。" in ppttext

    doc2 = N(
        title="列表",
        content="# 列表\n\n## 一节\n\n"
        + "\n".join(f"- 独立事项{i}" for i in range(1, 7))
        + "\n\n最终验收仍需客户签字。",
    )
    prs2 = Presentation(BytesIO(_export_pptx(doc2)))
    ppttext2 = "\n".join(sh.text for sl in prs2.slides for sh in sl.shapes if sh.has_text_frame)
    assert "独立事项1" in ppttext2
    assert "独立事项6" in ppttext2
    assert "最终验收仍需客户签字。" in ppttext2


def test_r05_pdf_table_wraps_and_tail_visible():
    """R05: wide-table cells wrap inside the frame and heading + body stay
    together; the trailing cell text must be extractable from the PDF."""
    from io import BytesIO

    from pypdf import PdfReader

    from app.services.documents import _export_pdf

    cell = "配置说明：" + "部署约束与合规边界。" * 20 + "尾部：编号 SX-07 与最终验收条件不可分离。"
    content = (
        "# 宽表文档\n\n"
        "## 3.1 模型策略\n\n"
        "本地推理，不允许自动执行写操作。\n\n"
        "| 编号 | 配置项 | 详细说明 |\n"
        "| --- | --- | --- |\n"
        f"| SX-07 | 部署模式 | {cell} |\n"
    )
    doc = N(title="宽表文档", content=content)
    pdf_bytes = _export_pdf(doc)
    reader = PdfReader(BytesIO(pdf_bytes))
    extracted = "\n".join(page.extract_text() or "" for page in reader.pages)
    flat = extracted.replace("\n", "").replace(" ", "")
    assert "SX-07" in flat
    assert "尾部：编号SX-07与最终验收条件不可分离。" in flat

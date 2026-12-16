"""F01-F04 regression tests for codex document-final-acceptance-20260909.

Run: pytest tests/test_document_final_acceptance.py -q
"""
from io import BytesIO
from types import SimpleNamespace as N

from pypdf import PdfReader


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


def _tc(code="TC-009", metric="越权泄露次数", target="0", scenario="强制安全验收", description=""):
    return N(code=code, metric=metric, target=target, status="pending",
             scenario=scenario, description=description)


# ---- F01: only use-case + metric + value + unit + direction match passes ----

def test_f01_wrong_zero_target_different_wording_is_flagged():
    """'=5' instead of a zero leak target must be needs_review (was verified)."""
    bad = "TC-009 越权泄露次数=5，红队执行500次查询。"
    ok, missing = _quality("poc_proposal", bad, [], tcs=[_tc()])
    assert not ok, missing
    assert any("冲突" in m and "0" in m for m in missing), missing


def test_f01_correct_zero_target_stays_verified():
    """'=0' plus an unrelated query count must stay verified."""
    good = "TC-009 越权泄露次数=0，红队执行500次查询。"
    ok, missing = _quality("poc_proposal", good, [], tcs=[_tc()])
    assert ok, missing


def test_f01_wrong_accuracy_target_is_flagged():
    """'≥50%' against a '≥85%' target must be needs_review; the unrelated
    '200次' must not be allowed to verify it."""
    tc = _tc(metric="准确率", target="≥85%")
    bad = "TC-009 准确率≥50%，执行200次查询。"
    ok, missing = _quality("poc_proposal", bad, [], tcs=[tc])
    assert not ok, missing
    assert any("50%" in m for m in missing), missing


def test_f01_correct_accuracy_target_stays_verified():
    tc = _tc(metric="准确率", target="≥85%")
    good = "TC-009 准确率≥85%，执行200次查询。"
    ok, missing = _quality("poc_proposal", good, [], tcs=[tc])
    assert ok, missing


def test_f01_zero_target_without_separator_verified():
    """'越权泄露次数0次' (no '=') is a correct zero target."""
    good = "TC-009 越权泄露次数0次，红队执行500次查询。"
    ok, missing = _quality("poc_proposal", good, [], tcs=[_tc()])
    assert ok, missing


# ---- F02: source periods keep their units ----------------------------------

def test_f02_source_periods_keep_units():
    from app.services.documents import _source_periods

    periods, ordinals = _source_periods(
        "试点6周，备份35天，审计180天，密钥90天，第6周验收"
    )
    assert periods == {"6周", "35天", "180天", "90天"}, periods
    assert ordinals == {6.0}, ordinals


def test_f02_sourced_periods_not_flagged_unsourced():
    """Real risk-register periods that come from the source must not be
    reported as unsourced (was reported before the unit fix)."""
    risks = [
        N(status="open", severity="high", title="GPU 采购延期", description=""),
        N(status="open", severity="high", title="商业许可未取得", description=""),
    ]
    delivery = N(
        status="", phases=[{"order": 1, "name": "PoC", "duration": "6周", "description": ""}],
        milestones=[{"name": "试点验收", "due_week": "第6周", "criteria": ""}],
        wbs=[], dependencies=[], resources=[], risks=[], assumptions=[],
    )
    reqs = [
        _req("试点6周，备份35天，审计180天，密钥90天。", title="留存与周期", code="RQ-002"),
    ]
    sourced = (
        "## 风险登记册\n"
        "- GPU 采购延期：需在试点6周内完成采购，备份保留35天，审计日志180天，密钥90天轮换。\n"
        "- 商业许可未取得：阻塞验收。\n"
    )
    ok, missing = _quality("risk_register", sourced, reqs, delivery=delivery, risks=risks)
    assert ok, missing


def test_f02_truly_unsourced_period_still_flagged():
    risks = [
        N(status="open", severity="high", title="GPU 采购延期", description=""),
    ]
    delivery = N(
        status="", phases=[{"order": 1, "name": "PoC", "duration": "6周", "description": ""}],
        milestones=[], wbs=[], dependencies=[], resources=[], risks=[], assumptions=[],
    )
    unsourced = "## 风险登记册\n- GPU 采购延期：触发条件为未能在 P1 阶段前 3 周完成采购与交付。\n"
    ok, missing = _quality("risk_register", unsourced, [], delivery=delivery, risks=risks)
    assert not ok
    assert any("无来源期限「3周」" in m for m in missing), missing


# ---- F03: acknowledged coverage gaps are not false mappings ----------------

def test_f03_negative_statement_not_flagged():
    """A line that honestly says '无延迟用例，无法覆盖性能指标，需补充' is the
    correct handling and must not be reported as a false mapping."""
    reqs = [
        _req("80并发持续30分钟，P95端到端延迟≤2.5秒。", title="端到端性能", code="RQ-001"),
        _req("隔离部署，原文留内网，备份35天，审计180天。", title="数据安全", code="RQ-002"),
    ]
    tcs = [
        N(code="TC-001", metric="知识检索准确率", target="≥85%", scenario="检索", description=""),
        N(code="TC-008", metric="知识检索准确率", target="≥85%", scenario="检索", description=""),
        N(code="TC-009", metric="越权泄露次数", target="0", scenario="强制安全", description=""),
    ]
    good = (
        "## 3.2 覆盖关系说明\n"
        "- **RQ-001（性能）**：现有测试用例均为准确率类（TC-001~TC-008）与越权类（TC-009），"
        "**无延迟/并发类测试用例**，无法覆盖性能指标。**需补充对应性能测试**"
        "（80并发持续30分钟，P95端到端延迟≤2.5秒）。\n"
        "- **RQ-002（隔离部署）**：现有用例无法覆盖数据驻留、备份保留35天、审计日志保留180天等要求。"
        "**需补充数据隔离与留存合规测试**。\n"
    )
    ok, missing = _quality("requirement_analysis", good, reqs, tcs=tcs)
    assert ok, missing


def test_f03_positive_false_coverage_still_flagged():
    """Positively claiming an accuracy case covers a latency requirement must
    still be intercepted."""
    reqs = [
        _req("80并发持续30分钟，P95端到端延迟≤2.5秒。", title="端到端性能", code="RQ-001"),
    ]
    tcs = [
        N(code="TC-001", metric="知识检索准确率", target="≥85%", scenario="检索", description=""),
    ]
    bad = "## 追溯矩阵\n| RQ-001 | TC-001 | 知识检索准确率≥85% |\n"
    ok, missing = _quality("requirement_analysis", bad, reqs, tcs=tcs)
    assert not ok
    assert any("RQ-001" in m and "需补充对应测试" in m for m in missing), missing


# ---- F04: heading binding without nested KeepTogether ----------------------

def _export(content, title="分页检查"):
    from app.services.documents import _export_pdf

    doc = N(title=title, content=content)
    pdf_bytes = _export_pdf(doc)
    reader = PdfReader(BytesIO(pdf_bytes))
    texts = [(p.extract_text() or "").strip() for p in reader.pages]
    return len(reader.pages), texts


def test_f04_minimal_sections_render_on_one_page():
    """The codex minimal repro (3 tiny sections) must fit on a single body page.
    Sprint 20-A adds a cover + TOC page before the body, so the three sections
    must all appear on one page after the front matter."""
    content = (
        "# 分页检查\n\n"
        "## 第一节\n- 短句甲\n\n"
        "## 第二节\n- 短句乙\n\n"
        "## 第三节\n- 短句丙\n"
    )
    pages, texts = _export(content)
    assert pages >= 2, (pages, texts)  # cover + toc + single body page
    body_pages = [t for t in texts if "● 短句甲" in t]
    assert len(body_pages) == 1, (pages, texts)
    assert "第三节" in body_pages[0], (pages, texts)


def test_f04_heading_stays_with_following_list():
    """A heading must not be stranded at the bottom of a page while its list
    starts on the next page."""
    content = (
        "# 标题绑定\n\n"
        + "长段落内容需要换行。确保正文足够长以触发跨页。" * 120 + "\n\n"
        + "## 方案约束\n- 约束项甲\n- 约束项乙\n"
    )
    pages, texts = _export(content, title="标题绑定")
    assert pages >= 2
    # the TOC page also mentions the heading, so anchor on the list bullet:
    # wherever the list item lands, the heading must be on the same page
    body = [t for t in texts if "约束项甲" in t]
    assert body and all("方案约束" in t for t in body), (pages, texts)


def test_f04_long_list_can_span_pages_without_blank_waste():
    """A long list must flow over pages; no page may be nearly empty."""
    items = "\n".join(f"- 独立事项{i}" for i in range(1, 80))
    content = f"# 长列表\n\n## 清单\n{items}\n\n结尾结论保留。"
    pages, texts = _export(content, title="长列表")
    assert pages > 1
    for i, t in enumerate(texts):
        assert len(t) > 20, (i, t)


def test_f04_long_table_spans_pages_and_tail_visible():
    """Long tables may split across pages and the tail row must survive."""
    rows = "\n".join(
        f"| C-{i:03d} | 行内容{i} | 配置说明第{i}项尾部条件不得丢失 |" for i in range(1, 90)
    )
    content = (
        "# 长表\n\n## 明细表\n\n"
        "| 编号 | 名称 | 说明 |\n| --- | --- | --- |\n" + rows + "\n"
    )
    pages, texts = _export(content, title="长表")
    assert pages > 1
    flat = "".join(texts).replace("\n", "")
    assert "C-001" in flat and "C-089" in flat

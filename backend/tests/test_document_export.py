import uuid

from fastapi.testclient import TestClient


def _package_manifest(payload: bytes) -> list[dict]:
    import json
    import zipfile
    from io import BytesIO

    with zipfile.ZipFile(BytesIO(payload)) as zf:
        return json.loads(zf.read("manifest.json"))


def _make_project(client: TestClient, name: str | None = None) -> str:
    resp = client.post(
        "/api/v1/projects",
        json={"name": name or f"Export-{uuid.uuid4().hex[:8]}"},
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _seed_document(client: TestClient, pid: str) -> str:
    doc = client.post(
        f"/api/v1/projects/{pid}/documents/generate",
        json={"doc_type": "executive_summary"},
    )
    assert doc.status_code == 201, doc.text[:300]
    return doc.json()["id"]


def _seed_all_documents(client: TestClient, pid: str) -> None:
    """Generate every document type explicitly.

    Sprint 33: packaging stopped filling gaps, so a test that wants a complete
    bundle has to ask for one — which is the point of the change.
    """
    from app.models.document import DOCUMENT_TYPES

    for doc_type in DOCUMENT_TYPES:
        resp = client.post(
            f"/api/v1/projects/{pid}/documents/generate",
            json={"doc_type": doc_type},
        )
        assert resp.status_code == 201, f"{doc_type}: {resp.text[:200]}"


def test_export_markdown(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        doc_id = _seed_document(client, pid)
        resp = client.get(f"/api/v1/projects/{pid}/documents/{doc_id}/export?format=md")
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/markdown")
        assert "attachment" in resp.headers["content-disposition"]
        assert resp.content.startswith(b"#")
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_export_docx(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        doc_id = _seed_document(client, pid)
        resp = client.get(f"/api/v1/projects/{pid}/documents/{doc_id}/export?format=docx")
        assert resp.status_code == 200
        assert "vnd.openxmlformats-officedocument" in resp.headers["content-type"]
        # docx is a zip: magic bytes PK
        assert resp.content[:2] == b"PK"
        assert resp.headers["content-disposition"].endswith(".docx") and (
            "filename*=UTF-8''" in resp.headers["content-disposition"]
        )
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_export_pdf(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        doc_id = _seed_document(client, pid)
        resp = client.get(f"/api/v1/projects/{pid}/documents/{doc_id}/export?format=pdf")
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "application/pdf"
        # PDF magic: %PDF
        assert resp.content[:4] == b"%PDF"
        assert resp.headers["content-disposition"].endswith(".pdf") and (
            "filename*=UTF-8''" in resp.headers["content-disposition"]
        )
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_export_pptx(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        doc_id = _seed_document(client, pid)
        resp = client.get(f"/api/v1/projects/{pid}/documents/{doc_id}/export?format=pptx")
        assert resp.status_code == 200
        assert "presentationml" in resp.headers["content-type"]
        assert resp.content[:2] == b"PK"
        assert resp.headers["content-disposition"].endswith(".pptx") and (
            "filename*=UTF-8''" in resp.headers["content-disposition"]
        )
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_export_unsupported_format_and_404(client: TestClient) -> None:
    pid = _make_project(client)
    other = _make_project(client)
    try:
        doc_id = _seed_document(client, pid)
        assert client.get(f"/api/v1/projects/{pid}/documents/{doc_id}/export?format=ppt").status_code == 422
        assert client.get(f"/api/v1/projects/{other}/documents/{doc_id}/export").status_code == 404
        assert client.get(f"/api/v1/projects/{pid}/documents/nope/export").status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid}")
        client.delete(f"/api/v1/projects/{other}")


def test_package_deliverables_zip(client: TestClient) -> None:
    """Sprint 20-C: bundle md/docx/pdf of every document type, plus a README.

    Sprint 33 changed how the documents come to exist: this used to rely on the
    package endpoint generating all eight of them, which is exactly the long
    work in a GET that was removed. Every structural assertion below is
    unchanged — only the setup now asks for the documents explicitly.
    """
    pid = _make_project(client)
    try:
        _seed_all_documents(client, pid)
        resp = client.get(f"/api/v1/projects/{pid}/documents/package")
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "application/zip"
        assert resp.content[:2] == b"PK"
        manifest = _package_manifest(resp.content)
        assert len(manifest) == 8
        assert "executive_summary" in {m["doc_type"] for m in manifest}
        # all 8 types present, each with 3 formats + README and manifest
        import zipfile
        from io import BytesIO

        with zipfile.ZipFile(BytesIO(resp.content)) as zf:
            names = zf.namelist()
            assert "README.md" in names
            assert "manifest.json" in names
            assert zf.testzip() is None
            for t in (
                "requirement_analysis", "clarification_list", "solution_proposal",
                "technical_proposal", "poc_proposal", "implementation_plan",
                "risk_register", "executive_summary",
            ):
                assert f"docs/{t}.md" in names
                assert f"docs/{t}.docx" in names
                assert f"docs/{t}.pdf" in names
            # customer-facing bundles must not leak the internal product name
            readme = zf.read("README.md").decode("utf-8")
            assert "SolutionPilot Document Center" not in readme
            assert "Confidential · 生成日期" in readme
            md = zf.read("docs/executive_summary.md").decode("utf-8")
            assert "SolutionPilot Document Center" not in md
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_export_pdf_body_page_numbers_restart_after_front_matter(client: TestClient) -> None:
    """Sprint 20-followup: cover + revision + TOC carry no page number; the
    first body page shows 第 1 页 / 共 N 页 (counting body pages only)."""
    pid = _make_project(client)
    try:
        doc_id = _seed_document(client, pid)
        resp = client.get(f"/api/v1/projects/{pid}/documents/{doc_id}/export?format=pdf")
        assert resp.status_code == 200
        from io import BytesIO

        from pypdf import PdfReader

        reader = PdfReader(BytesIO(resp.content))
        texts = [p.extract_text() or "" for p in reader.pages]
        assert len(texts) >= 4, len(texts)  # cover + revision + toc + body
        # cover page: no page-number footer (密级 meta line is expected)
        assert "/ 共" not in texts[0], texts[0]
        # revision page: no page-number footer
        assert "修订记录" in texts[1], texts[1]
        assert "第 " not in texts[1], texts[1]
        # toc page: header + confidentiality, but no page-number footer
        assert "Confidential" in texts[2], texts[2]
        assert "第 " not in texts[2], texts[2]
        # first body page restarts at 1, totals count body pages only
        assert "第 1 页 / 共 1 页" in texts[3], texts[3]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_export_docx_three_sections_with_body_number_restart(client: TestClient) -> None:
    """Sprint 20-followup: cover/TOC/body are separate sections; cover has no
    header/footer, TOC has header only, body restarts numbering at 1."""
    pid = _make_project(client)
    try:
        doc_id = _seed_document(client, pid)
        resp = client.get(f"/api/v1/projects/{pid}/documents/{doc_id}/export?format=docx")
        assert resp.status_code == 200
        from io import BytesIO

        from docx import Document
        from docx.oxml.ns import qn

        d = Document(BytesIO(resp.content))
        assert len(d.sections) == 3, len(d.sections)
        cover, toc_sec, body = d.sections
        assert cover.header.paragraphs[0].text.strip() == ""
        assert cover.footer.paragraphs[0].text.strip() == ""
        assert toc_sec.header.paragraphs[0].text.strip() != ""
        assert toc_sec.footer.paragraphs[0].text.strip() == ""
        assert "PAGE" in body.footer.paragraphs[0]._p.xml
        pg = body._sectPr.find(qn("w:pgNumType"))
        assert pg is not None and pg.get(qn("w:start")) == "1"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_document_api_exposes_missing_targets(client: TestClient) -> None:
    """Sprint 20-followup: generated docs carry per-fact target tabs."""
    pid = _make_project(client)
    try:
        doc_id = _seed_document(client, pid)
        doc = client.get(f"/api/v1/projects/{pid}/documents/{doc_id}").json()
        assert "missing_targets" in doc
        assert len(doc["missing_targets"]) == len(doc["missing_facts"])
        listing = client.get(f"/api/v1/projects/{pid}/documents").json()
        found = next(x for x in listing if x["id"] == doc_id)
        assert "missing_targets" in found
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_package_uses_latest_document_of_each_type(client: TestClient) -> None:
    """Regression: packaging must ship the NEWEST copy of a type, not the
    oldest draft (list_documents is newest-first; a dict comprehension used to
    keep the last — i.e. oldest — row)."""
    import zipfile as _zipfile
    from io import BytesIO

    pid = _make_project(client)
    try:
        _seed_document(client, pid)
        second = _seed_document(client, pid)
        latest = client.get(f"/api/v1/projects/{pid}/documents/{second}").json()

        resp = client.get(f"/api/v1/projects/{pid}/documents/package")
        assert resp.status_code == 200
        manifest = _package_manifest(resp.content)
        entry = next(m for m in manifest if m["doc_type"] == "executive_summary")
        assert entry["version"] == latest["version"]
        # manifest uses isoformat() (+00:00) while the API serialises Z
        assert entry["created_at"][:19] == latest["created_at"][:19]

        with _zipfile.ZipFile(BytesIO(resp.content)) as zf:
            packed = zf.read("docs/executive_summary.md").decode("utf-8").strip()
        # Repair 02-A: the packed Markdown is the NEWEST document rendered through
        # the same effective-status export view as the single-file MD export (it is
        # no longer the bare persisted body). Assert both: newest copy shipped AND
        # parity with the single-file export.
        exported = client.get(
            f"/api/v1/projects/{pid}/documents/{second}/export?format=md"
        )
        assert exported.status_code == 200
        assert packed == exported.content.decode("utf-8").strip()
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_package_does_not_generate_missing_documents(client: TestClient) -> None:
    """Sprint 33 — the removed behaviour, asserted as removed.

    The package endpoint used to generate every missing document type, i.e. up
    to eight DocumentAgent LLM calls inside a GET that held a database
    connection. The `documents` list is checked *after* packaging to prove
    nothing was created as a side effect: without that assertion, a future
    regression could reintroduce the work and this test would still pass.
    """
    import zipfile as _zipfile
    from io import BytesIO

    pid = _make_project(client)
    try:
        # no documents yet -> an explicit conflict, not a hollow "successful" zip
        resp = client.get(f"/api/v1/projects/{pid}/documents/package")
        assert resp.status_code == 409, resp.text
        assert client.get(f"/api/v1/projects/{pid}/documents").json() == []

        # one document -> a package with exactly that one, and the gap reported
        _seed_document(client, pid)
        resp = client.get(f"/api/v1/projects/{pid}/documents/package")
        assert resp.status_code == 200, resp.text
        assert client.get(f"/api/v1/projects/{pid}/documents").json().__len__() == 1

        manifest = _package_manifest(resp.content)
        assert [m["doc_type"] for m in manifest] == ["executive_summary"]

        with _zipfile.ZipFile(BytesIO(resp.content)) as zf:
            names = set(zf.namelist())
            assert "docs/executive_summary.md" in names
            assert "docs/requirement_analysis.md" not in names
            readme = zf.read("README.md").decode("utf-8")
        # the bundle must say what it is missing rather than read as complete
        assert "未包含的文档类型" in readme
        assert "Requirement Analysis" in readme  # DOCUMENT_TYPE_LABELS[...]
        assert "`requirement_analysis`" in readme
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_package_issues_a_bounded_number_of_queries(client: TestClient) -> None:
    """Sprint 33 — the query fan-out must not come back.

    The source fingerprint was computed inside the per-document loop, so 88 of
    the request's 91 statements were the same 11 queries repeated once per
    document type. Measured before the fix: 91. After: ~13. The bound is set
    well above the real number so ordinary refactors do not trip it, while a
    return of the per-document fan-out (which is 8x) cannot slip through.
    """
    from sqlalchemy import event

    from app.core.database import engine

    pid = _make_project(client)
    statements: list[str] = []

    def _record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    try:
        _seed_all_documents(client, pid)

        event.listen(engine, "before_cursor_execute", _record)
        try:
            resp = client.get(f"/api/v1/projects/{pid}/documents/package")
        finally:
            event.remove(engine, "before_cursor_execute", _record)

        assert resp.status_code == 200
        # 8 fingerprints would add 88; anything under 40 means it is computed once
        assert len(statements) < 40, (
            f"{len(statements)} statements for one package request — "
            "the per-document query fan-out is back"
        )
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_package_manifest_preserves_chinese_in_utf8(client: TestClient) -> None:
    """Chinese titles stay in the ZIP manifest and never enter response headers."""
    pid = _make_project(client, name="验收中文项目-知识助手")
    try:
        _seed_document(client, pid)
        resp = client.get(f"/api/v1/projects/{pid}/documents/package")
        assert resp.status_code == 200
        assert resp.content[:2] == b"PK"
        assert "x-package-manifest" not in resp.headers
        assert resp.headers["x-package-manifest-location"] == "manifest.json"
        assert _package_manifest(resp.content)[0]["doc_type"] == "executive_summary"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_parse_table_folds_cell_wrap_and_keeps_following_table(client: TestClient) -> None:
    """Regression: LLM output sometimes puts a newline inside a table cell.
    The parser must fold the wrapped line back into the previous row (so the
    table is not torn into fragments) and must NOT swallow a real paragraph
    that sits between two tables."""
    from app.services.documents import parse_md_blocks

    content = (
        "# T\n"
        "| 验证目标 | 说明 |\n"
        "| --- | --- |\n"
        "| 目标一 | 本PoC面向Acme Corp（制造业，5000 |\n"
        "名员工内部知识问答场景），在真实业务文档样本上验证企业级AI知识助手的核心AI |\n"
        "| 目标二 | 能力，为正式方案提供可验证依据。具体目标如下： |\n"
        "表格后正常段落，不应被吞。\n"
        "| 甲 | 乙 |\n"
        "| --- | --- |\n"
        "| 1 | 2 |\n"
    )
    blocks = parse_md_blocks(content)
    tables = [p for k, p in blocks if k == "table"]
    paras = [p for k, p in blocks if k == "p"]

    assert len(tables) == 2, [t["headers"] for t in tables]
    first = tables[0]
    assert first["headers"] == ["验证目标", "说明"]
    # wrapped line folded into row 1, second row intact
    assert "5000" in first["rows"][0][1] and "名员工" in first["rows"][0][1]
    assert first["rows"][1][0] == "目标二"
    # the paragraph between the two tables must survive
    assert any("不应被吞" in p for p in paras)
    assert tables[1]["headers"] == ["甲", "乙"]


def test_strip_md_folds_physical_newlines_inside_paragraphs(client: TestClient) -> None:
    """Regression: LLM wraps sentences across physical lines; a literal \n in
    DOCX/PDF text becomes a hard break that tears paragraphs apart (rendered
    as ragged lines with trailing whitespace). It must fold into one space."""
    from app.services.documents import _strip_md

    assert _strip_md(
        "本PoC面向Acme Corp（制造业，5000\n名员工内部知识问答场景），验证核心AI能力。"
    ) == "本PoC面向Acme Corp（制造业，5000 名员工内部知识问答场景），验证核心AI能力。"
    assert _strip_md(
        "统一接入网关（Spring Cloud Gateway +\nOAuth2）负责安全连接。"
    ) == "统一接入网关（Spring Cloud Gateway + OAuth2）负责安全连接。"
    # independent paragraphs separated by blank lines stay separate
    from app.services.documents import parse_md_blocks

    paras = [p for k, p in parse_md_blocks("# T\n\n第一段。\n\n第二段。") if k == "p"]
    assert [p for p in paras] == ["第一段。", "第二段。"]


# ---------------------------------------------------------------------------
# RC4-B1 BLOCKER-01 — one table row taller than the page frame used to make the
# document's PDF impossible to build, which turned `/documents/package` into a
# 500 for the whole bundle. Two independent fixes are pinned here: the row is
# rendered as paragraphs instead of a table row, and packaging no longer dies
# when any single export fails.
# ---------------------------------------------------------------------------


def _fake_document(content: str, doc_type: str = "requirement_analysis"):
    """Stand-in for the ORM object: `_export_pdf` reads only these fields."""
    from datetime import datetime
    from types import SimpleNamespace

    return SimpleNamespace(
        content=content,
        title="需求分析报告",
        doc_type=doc_type,
        version="1.0",
        verification_status="verified",
        created_at=datetime(2026, 9, 18, 12, 0),
        missing_facts=None,
        generated_at=None,
        source_hash=None,
        id="00000000-0000-0000-0000-000000000000",
        project_id="00000000-0000-0000-0000-000000000001",
    )


def _row_taller_than_page_markdown() -> str:
    """One ~1200-char cell in a 3-column table.

    At the column width the PDF uses (≈160pt) that cell wraps to roughly 60
    lines, i.e. ~800pt against a 705pt text frame — taller than a whole page.
    """
    long_cell = "全国公共资源交易平台交换通道切换与保障服务" * 50
    return (
        "# 需求分析报告\n\n"
        "## 1. 来源材料清单\n\n"
        "| 材料标题 | 来源 | 要点 |\n"
        "| --- | --- | --- |\n"
        f"| 采购需求书 | customer | {long_cell} |\n"
    )


def test_frame_size_excludes_reportlab_frame_padding(client: TestClient) -> None:
    """Tables must be sized to the space INSIDE the frame.

    Sizing them from the margin box made every table 12pt wider than its frame;
    reportlab swallows that overflow by default, so it never failed loudly.
    """
    from app.services.documents_export import _frame_size

    width, height = _frame_size(493.228346456693, 717.1653543307089)
    assert round(width, 3) == 481.228
    assert round(height, 3) == 705.165


def test_oversized_table_row_is_detected_by_measurement(client: TestClient) -> None:
    """The precondition of the crash, asserted before pinning the fix to it."""
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph

    from app.services.documents_export import (
        _measure_row_heights,
        _register_pdf_cn_font,
        _strip_md,
        _table_widths,
        parse_md_blocks,
    )

    _register_pdf_cn_font()
    table = next(p for k, p in parse_md_blocks(_row_taller_than_page_markdown()) if k == "table")
    assert isinstance(table, dict)  # narrows the object-typed block payload
    style = ParagraphStyle("cell", fontName="STSong-Light", fontSize=9.5, leading=13.5)
    style.wordWrap = "CJK"
    style.splitLongWords = 0
    widths = _table_widths(table["headers"], 481.228)
    data = [[Paragraph(_strip_md(c), style) for c in table["headers"]]]
    data += [
        [Paragraph(_strip_md(row[j]), style) for j in range(len(table["headers"]))]
        for row in table["rows"]
    ]

    heights = _measure_row_heights(data, widths, 481.228, 705.165)
    assert heights, "measurement returned nothing"
    # header + the long row together exceed the frame, so no page can hold them
    assert heights[0] + heights[1] > 705.165, heights


def test_pdf_export_survives_row_taller_than_page(client: TestClient) -> None:
    """reportlab splits a table only BETWEEN rows, so one over-tall row made
    `build()` raise LayoutError and no PDF was produced at all (BLOCKER-01).

    The row is now emitted as labelled paragraphs: every fact survives and the
    page continues.
    """
    from app.services.documents_export import _export_pdf

    pdf = _export_pdf(_fake_document(_row_taller_than_page_markdown()))
    assert pdf[:4] == b"%PDF"
    assert len(pdf) > 1000


def test_package_reports_a_format_that_failed_to_export(
    client: TestClient, monkeypatch
) -> None:
    """A single unrenderable document must not sink the whole deliverable ZIP.

    Before: any export exception propagated out of the packaging loop, so the
    endpoint answered 500 and the caller received nothing — not even the
    Markdown that had already been written into the archive.
    """
    import zipfile as _zipfile
    from io import BytesIO

    from app.services import documents as documents_service
    from app.services.documents_export import _export_pdf as real_export_pdf

    def _explode(doc, project=None, confirmation=None):
        if doc.doc_type == "requirement_analysis":
            raise RuntimeError("simulated reportlab failure")
        return real_export_pdf(doc, project, confirmation)

    monkeypatch.setattr(documents_service, "_export_pdf", _explode)

    pid = _make_project(client)
    try:
        _seed_all_documents(client, pid)
        resp = client.get(f"/api/v1/projects/{pid}/documents/package")
        assert resp.status_code == 200, resp.text
        assert resp.content[:2] == b"PK"

        manifest = {m["doc_type"]: m for m in _package_manifest(resp.content)}
        broken = manifest["requirement_analysis"]
        assert broken["formats"] == ["md", "docx"]
        assert "RuntimeError" in broken["export_errors"]["pdf"]
        # the other documents are untouched by one bad sibling
        assert manifest["executive_summary"]["formats"] == ["md", "docx", "pdf"]
        assert manifest["executive_summary"]["export_errors"] == {}

        with _zipfile.ZipFile(BytesIO(resp.content)) as zf:
            names = set(zf.namelist())
            assert "docs/requirement_analysis.md" in names
            assert "docs/requirement_analysis.docx" in names
            assert "docs/requirement_analysis.pdf" not in names
            assert "docs/executive_summary.pdf" in names
            readme = zf.read("README.md").decode("utf-8")

        # the bundle says which format is missing rather than reading as complete
        assert "## 导出异常" in readme
        assert "`docs/requirement_analysis`" in readme
        # ...and the manifest column must not advertise a file that is absent
        assert "`docs/requirement_analysis.pdf`" not in readme
    finally:
        client.delete(f"/api/v1/projects/{pid}")

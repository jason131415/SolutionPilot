"""2026-09-16: data-confirmation marker on documents (draft vs confirmed).

Covers the three product risks found on 2026-09-15 (docs/.workbuddy memory):
1. "verified" (document faithful to its data) must not read as
   "customer-confirmed" — every document carries an explicit 数据状态 line;
2. generate/export surface the confirmation status (draft until requirements
   are confirmed and clarifications answered);
3. template documents render Chinese status labels instead of raw English
   enums (proposed/confirmed/open).
"""
import io
import uuid

from fastapi.testclient import TestClient

from app.services.documents import _cn_status_enums, _inject_doc_status


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"Conf-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _add_input(client: TestClient, pid: str, content: str) -> None:
    client.post(
        f"/api/v1/projects/{pid}/inputs",
        json={"title": "source", "content": content, "source": "customer"},
    )


def _prepare(client: TestClient, pid: str) -> None:
    _add_input(
        client,
        pid,
        "客户需要企业级 AI 知识助手，覆盖 5000 名员工。\n"
        "必须集成 SharePoint、Confluence。\n"
        "要求数据不出域，符合安全合规要求。",
    )
    client.post(f"/api/v1/projects/{pid}/requirements/analyze")
    client.post(f"/api/v1/projects/{pid}/clarifications/generate")
    client.post(f"/api/v1/projects/{pid}/risks/generate")
    client.post(f"/api/v1/projects/{pid}/solution/generate")
    client.post(f"/api/v1/projects/{pid}/ai-design/generate")
    client.post(f"/api/v1/projects/{pid}/review")
    client.post(f"/api/v1/projects/{pid}/poc/generate")
    client.post(f"/api/v1/projects/{pid}/delivery/generate")


def _confirm_all_requirements(client: TestClient, pid: str) -> None:
    for r in client.get(f"/api/v1/projects/{pid}/requirements").json():
        resp = client.post(f"/api/v1/projects/{pid}/requirements/{r['id']}/confirm")
        assert resp.status_code in (200, 201), resp.text


def _answer_all_clarifications(client: TestClient, pid: str) -> None:
    for c in client.get(f"/api/v1/projects/{pid}/clarifications").json():
        resp = client.post(
            f"/api/v1/projects/{pid}/clarifications/{c['id']}/answer",
            json={"answer": "已确认"},
        )
        assert resp.status_code in (200, 201), resp.text


# ---- confirmation_summary / injection (unit) --------------------------------


def test_inject_doc_status_appends_inside_header_blockquote() -> None:
    content = (
        "# 项目文档\n\n"
        "> 需求分析 · Confidential\n"
        "> 生成日期：2026-09-16\n\n"
        "## 正文\n"
    )
    out = _inject_doc_status(
        content,
        {"status": "草案", "detail": "需求 1/3 已确认", "draft": True},
    )
    assert "> 数据状态：草案（需求 1/3 已确认）" in out
    # stays inside the header blockquote, before the first section heading
    assert out.index("> 数据状态") < out.index("## 正文")


def test_inject_doc_status_fallback_when_no_blockquote() -> None:
    content = "## 无标题头文档\n\n正文内容\n"
    out = _inject_doc_status(
        content,
        {"status": "已确认", "detail": "需求 3/3 已确认", "draft": False},
    )
    assert out.startswith("## 无标题头文档")
    assert "> 数据状态：已确认（需求 3/3 已确认）" in out


def test_cn_status_enums_replaces_standalone_status_words_only() -> None:
    content = (
        "| RQ-001 | ... | proposed |\n"
        "| RQ-002 | ... | confirmed |\n"
        "正文段落提到 proposed 状态与 rejected 需求。\n"
        "open source 与 open question 应保留，open 不替换。"
    )
    out = _cn_status_enums(content)
    assert "proposed" not in out and "待确认" in out
    assert "confirmed" not in out and "已确认" in out
    assert "rejected" not in out and "已拒绝" in out
    assert "open source" in out and "open question" in out


# ---- API: draft until data confirmed ---------------------------------------


def test_document_is_draft_and_carries_status_line_until_confirmed(
    client: TestClient, monkeypatch
) -> None:
    from app.agents.document_agent import DocumentAgent

    monkeypatch.setattr(
        DocumentAgent, "run_document",
        lambda self, db, project_id, task, input_context: ("fallback", "", None),
    )
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        resp = client.post(
            f"/api/v1/projects/{pid}/documents/generate",
            json={"doc_type": "requirement_analysis"},
        )
        assert resp.status_code == 201, resp.text
        doc = resp.json()
        # confirmation reflects the data state (not verification)
        assert doc["confirmation"]["draft"] is True
        assert doc["confirmation"]["status"] == "草案"
        assert doc["confirmation"]["reasons"], "draft must explain why"
        assert "数据状态：草案" in doc["content"]
        # template table renders Chinese status, not raw English enums
        assert "待确认" in doc["content"]
        assert "| proposed |" not in doc["content"]

        listing = client.get(f"/api/v1/projects/{pid}/documents").json()
        assert listing, "at least one document listed"
        for item in listing:
            assert item["confirmation"]["draft"] is True
            assert "数据状态" in client.get(
                f"/api/v1/projects/{pid}/documents/{item['id']}"
            ).json()["content"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_document_is_confirmed_after_requirements_and_clarifications_closed(
    client: TestClient, monkeypatch
) -> None:
    from app.agents.document_agent import DocumentAgent

    monkeypatch.setattr(
        DocumentAgent, "run_document",
        lambda self, db, project_id, task, input_context: ("fallback", "", None),
    )
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        _confirm_all_requirements(client, pid)
        _answer_all_clarifications(client, pid)
        resp = client.post(
            f"/api/v1/projects/{pid}/documents/generate",
            json={"doc_type": "executive_summary"},
        )
        assert resp.status_code == 201, resp.text
        doc = resp.json()
        assert doc["confirmation"]["draft"] is False
        assert doc["confirmation"]["status"] == "已确认"
        assert doc["confirmation"]["reasons"] == []
        assert "数据状态：已确认" in doc["content"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- exports carry the status ----------------------------------------------


def test_export_docx_cover_carries_data_status(client: TestClient, monkeypatch) -> None:
    from docx import Document as WordDocument

    from app.agents.document_agent import DocumentAgent

    monkeypatch.setattr(
        DocumentAgent, "run_document",
        lambda self, db, project_id, task, input_context: ("fallback", "", None),
    )
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        doc_id = client.post(
            f"/api/v1/projects/{pid}/documents/generate",
            json={"doc_type": "requirement_analysis"},
        ).json()["id"]
        resp = client.get(
            f"/api/v1/projects/{pid}/documents/{doc_id}/export?format=docx"
        )
        assert resp.status_code == 200, resp.text
        wd = WordDocument(io.BytesIO(resp.content))
        meta = [
            (r.cells[0].text, r.cells[1].text)
            for t in wd.tables for r in t.rows
        ]
        assert any(
            k == "文档状态" and "草案" in v for k, v in meta
        ), f"cover meta missing 文档状态: {meta}"
        # cover subtitle carries a red 草案 marker
        texts = [p.text for p in wd.paragraphs]
        assert any(" · 草案" in t for t in texts), texts
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_export_pdf_cover_carries_data_status(client: TestClient, monkeypatch) -> None:
    from pypdf import PdfReader

    from app.agents.document_agent import DocumentAgent

    monkeypatch.setattr(
        DocumentAgent, "run_document",
        lambda self, db, project_id, task, input_context: ("fallback", "", None),
    )
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        doc_id = client.post(
            f"/api/v1/projects/{pid}/documents/generate",
            json={"doc_type": "requirement_analysis"},
        ).json()["id"]
        resp = client.get(
            f"/api/v1/projects/{pid}/documents/{doc_id}/export?format=pdf"
        )
        assert resp.status_code == 200, resp.text
        reader = PdfReader(io.BytesIO(resp.content))
        cover = reader.pages[0].extract_text() or ""
        assert "文档状态" in cover, cover
        assert "草案" in cover, cover
    finally:
        client.delete(f"/api/v1/projects/{pid}")

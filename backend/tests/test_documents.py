import uuid

from fastapi.testclient import TestClient

from app.models.document import DOCUMENT_TYPES


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"DocTest-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _add_input(client: TestClient, pid: str, content: str) -> None:
    client.post(
        f"/api/v1/projects/{pid}/inputs",
        json={"title": "source", "content": content, "source": "customer"},
    )


SAMPLE_CONTENT = (
    "客户需要建立企业级 AI 知识助手，覆盖 5000 名员工。\n"
    "必须集成 SharePoint、Confluence、ERP、CRM 系统。\n"
    "需要支持内部知识问答与文档检索。\n"
    "要求数据不出域，符合安全合规要求。\n"
    "关注私有化部署，预算有限，希望在 3 个月内上线。"
)


def _prepare(client: TestClient, pid: str) -> None:
    _add_input(client, pid, SAMPLE_CONTENT)
    client.post(f"/api/v1/projects/{pid}/requirements/analyze")
    client.post(f"/api/v1/projects/{pid}/clarifications/generate")
    client.post(f"/api/v1/projects/{pid}/risks/generate")
    client.post(f"/api/v1/projects/{pid}/solution/generate")
    client.post(f"/api/v1/projects/{pid}/ai-design/generate")
    client.post(f"/api/v1/projects/{pid}/review")
    client.post(f"/api/v1/projects/{pid}/poc/generate")
    client.post(f"/api/v1/projects/{pid}/delivery/generate")


# ---- generate (spec §11.3, Markdown only) ----------------------------------


def test_generate_all_eight_doc_types(client: TestClient, monkeypatch) -> None:
    # Pin template path so content anchors stay deterministic regardless of env LLM key.
    from app.agents.document_agent import DocumentAgent

    monkeypatch.setattr(
        DocumentAgent, "run_document",
        lambda self, db, project_id, task, input_context: ("fallback", "", None),
    )
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        for doc_type in DOCUMENT_TYPES:
            resp = client.post(
                f"/api/v1/projects/{pid}/documents/generate", json={"doc_type": doc_type}
            )
            assert resp.status_code == 201, f"{doc_type}: {resp.text}"
            doc = resp.json()
            assert doc["doc_type"] == doc_type
            assert doc["title"]
            assert doc["content"].startswith("# "), f"{doc_type} not Markdown heading"
            assert doc["project_id"] == pid

        # cross-document content anchors
        docs = {
            d["doc_type"]: client.get(f"/api/v1/projects/{pid}/documents/{d['id']}").json()
            for d in client.get(f"/api/v1/projects/{pid}/documents").json()
        }
        assert "需求总数" in docs["requirement_analysis"]["content"]
        assert "RQ-" in docs["requirement_analysis"]["content"]
        assert "澄清问题清单" in docs["clarification_list"]["content"]
        assert "组件清单" in docs["solution_proposal"]["content"]
        assert "AI 能力决策" in docs["technical_proposal"]["content"]
        assert "Test Cases" in docs["poc_proposal"]["content"]
        assert "WBS" in docs["implementation_plan"]["content"]
        assert "需求与方案风险" in docs["risk_register"]["content"]
        assert "关键指标" in docs["executive_summary"]["content"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_generate_invalid_doc_type_422(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.post(
            f"/api/v1/projects/{pid}/documents/generate", json={"doc_type": "nope"}
        )
        assert resp.status_code == 422
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_generate_document_project_not_found_404(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/projects/nope/documents/generate", json={"doc_type": "executive_summary"}
    )
    assert resp.status_code == 404


# ---- list / get / delete ---------------------------------------------------


def test_documents_list_ordering_and_delete(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        client.post(
            f"/api/v1/projects/{pid}/documents/generate", json={"doc_type": "executive_summary"}
        )
        client.post(
            f"/api/v1/projects/{pid}/documents/generate", json={"doc_type": "risk_register"}
        )
        docs = client.get(f"/api/v1/projects/{pid}/documents").json()
        assert len(docs) == 2
        # newest first
        assert docs[0]["doc_type"] == "risk_register"
        assert docs[1]["doc_type"] == "executive_summary"

        doc_id = docs[1]["id"]
        got = client.get(f"/api/v1/projects/{pid}/documents/{doc_id}")
        assert got.status_code == 200
        assert "关键指标" in got.json()["content"]

        assert client.delete(f"/api/v1/projects/{pid}/documents/{doc_id}").status_code == 204
        docs = client.get(f"/api/v1/projects/{pid}/documents").json()
        assert len(docs) == 1
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_document_cross_project_404(client: TestClient) -> None:
    pid = _make_project(client)
    other = _make_project(client)
    try:
        _prepare(client, pid)
        doc_id = client.post(
            f"/api/v1/projects/{pid}/documents/generate", json={"doc_type": "executive_summary"}
        ).json()["id"]
        # other project cannot read or delete this doc
        assert client.get(f"/api/v1/projects/{other}/documents/{doc_id}").status_code == 404
        assert client.delete(f"/api/v1/projects/{other}/documents/{doc_id}").status_code == 404
        assert client.get(f"/api/v1/projects/{pid}/documents/{doc_id}").status_code == 200
    finally:
        client.delete(f"/api/v1/projects/{pid}")
        client.delete(f"/api/v1/projects/{other}")


def test_document_missing_404(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        assert client.get(f"/api/v1/projects/{pid}/documents/nope").status_code == 404
        assert client.delete(f"/api/v1/projects/{pid}/documents/nope").status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_llm_document_generation_persists_source_and_run(client: TestClient, monkeypatch) -> None:
    """LLM success path: markdown persisted, source_type=llm, AgentRun recorded."""
    llm_content = (
        "# AI 撰写的执行摘要\n\n"
        "## 背景\n\n"
        "本项目为 Enterprise AI Knowledge Assistant，基于 RQ-001 的需求与 12 个组件构建。\n\n"
        "## 方案要点\n\n"
        "- RAG 检索增强问答，本地模型优先\n"
        "- 权限隔离与数据不出域\n\n"
        "## 推荐\n\n进入 PoC 验证阶段，验收标准见 PoC 提案。"
    )
    calls = {}

    def fake_run(self, db, project_id, task, input_context):
        calls["ctx"] = input_context
        return "success", llm_content, None

    from app.agents.document_agent import DocumentAgent

    monkeypatch.setattr(DocumentAgent, "run_document", fake_run)
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        resp = client.post(
            f"/api/v1/projects/{pid}/documents/generate", json={"doc_type": "executive_summary"}
        )
        assert resp.status_code == 201, resp.text
        doc = resp.json()
        assert doc["source_type"] == "llm"
        assert doc["title"] == "AI 撰写的执行摘要"  # extracted from first H1
        # 2026-09-16: the data-confirmation line is injected into the header
        # on every path (LLM included); the LLM body itself is preserved.
        assert "> 数据状态：" in doc["content"]
        assert llm_content[llm_content.index("## 背景"):] in doc["content"]
        assert "## 部署形态依据" in doc["content"]
        assert "【DOC_TYPE】executive_summary" in calls["ctx"]
        assert "RQ-" in calls["ctx"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_llm_document_failure_falls_back_to_template(client: TestClient, monkeypatch) -> None:
    """LLM failure path: template persisted, source_type=template, content non-empty."""

    def fake_run(self, db, project_id, task, input_context):
        return "failed", "", None

    from app.agents.document_agent import DocumentAgent

    monkeypatch.setattr(DocumentAgent, "run_document", fake_run)
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        resp = client.post(
            f"/api/v1/projects/{pid}/documents/generate", json={"doc_type": "risk_register"}
        )
        assert resp.status_code == 201, resp.text
        doc = resp.json()
        assert doc["source_type"] == "template"
        assert doc["content"].startswith("# ")
        assert len(doc["content"]) > 100
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- purge old versions (Sprint 61) -----------------------------------------


def test_purge_old_versions_keeps_newest_per_type(client: TestClient, monkeypatch) -> None:
    """Regeneration piles up rows; the bulk purge keeps exactly the newest row
    per doc_type and reports honest counts. A second run is a no-op."""
    from app.agents.document_agent import DocumentAgent

    monkeypatch.setattr(
        DocumentAgent, "run_document",
        lambda self, db, project_id, task, input_context: ("fallback", "", None),
    )
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        gen1 = client.post(
            f"/api/v1/projects/{pid}/documents/generate",
            json={"doc_type": "executive_summary"},
        ).json()
        gen2_resp = client.post(
            f"/api/v1/projects/{pid}/documents/generate",
            json={"doc_type": "executive_summary"},
        )
        assert gen2_resp.status_code == 201, gen2_resp.text
        gen2 = gen2_resp.json()
        risk = client.post(
            f"/api/v1/projects/{pid}/documents/generate",
            json={"doc_type": "risk_register"},
        ).json()
        assert gen1["id"] != gen2["id"], "each generation must persist a new row"

        before = client.get(f"/api/v1/projects/{pid}/documents").json()
        assert len([d for d in before if d["doc_type"] == "executive_summary"]) == 2

        resp = client.post(f"/api/v1/projects/{pid}/documents/purge-old-versions")
        assert resp.status_code == 200, resp.text
        assert resp.json() == {"deleted": 1, "kept": 2}

        after = client.get(f"/api/v1/projects/{pid}/documents").json()
        assert {d["id"] for d in after} == {gen2["id"], risk["id"]}

        # idempotent: nothing stale left
        resp = client.post(f"/api/v1/projects/{pid}/documents/purge-old-versions")
        assert resp.status_code == 200
        assert resp.json() == {"deleted": 0, "kept": 2}
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_purge_old_versions_on_empty_project(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.post(f"/api/v1/projects/{pid}/documents/purge-old-versions")
        assert resp.status_code == 200
        assert resp.json() == {"deleted": 0, "kept": 0}
    finally:
        client.delete(f"/api/v1/projects/{pid}")

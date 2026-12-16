import uuid

from fastapi.testclient import TestClient


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"AITest-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _add_input(client: TestClient, pid: str, content: str) -> None:
    resp = client.post(
        f"/api/v1/projects/{pid}/inputs",
        json={"title": "source", "content": content, "source": "customer"},
    )
    assert resp.status_code == 201


SAMPLE_CONTENT = (
    "客户需要建立企业级 AI 知识助手，覆盖 5000 名员工。\n"
    "需要支持内部知识问答与文档检索。\n"
    "要求数据不出域，符合安全合规要求，关注私有化部署。\n"
    "预算有限，希望在 3 个月内上线。"
)


def _prepare(client: TestClient, pid: str) -> None:
    _add_input(client, pid, SAMPLE_CONTENT)
    client.post(f"/api/v1/projects/{pid}/requirements/analyze")
    client.post(f"/api/v1/projects/{pid}/solution/generate")


# ---- generate -------------------------------------------------------------


def test_generate_ai_design_answers_spec_8_decisions(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        resp = client.post(f"/api/v1/projects/{pid}/ai-design/generate")
        assert resp.status_code == 200
        d = resp.json()
        # capability decisions (spec §8 lines 79-81)
        assert "llm" in d["capabilities"]
        assert "rag" in d["capabilities"]
        # local model due to private deployment / data-stays-on-prem
        assert "本地模型" in d["model_strategy"]
        # strategies all present (spec §8 lines 82-83)
        for field in [
            "rag_strategy",
            "agent_strategy",
            "tool_strategy",
            "evaluation_strategy",
            "safety_strategy",
        ]:
            assert d[field], field
        # no agent/tool without evidence
        assert "agent" not in d["capabilities"]
        assert "tool" not in d["capabilities"]
        # rationale ties to requirements / constraints
        assert d["rationale"]
        assert any("RAG" in r for r in d["rationale"])
        assert any("数据不出域" in r or "私有化" in r for r in d["rationale"])
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_generate_ai_design_agent_and_mcp_capabilities(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _add_input(
            client,
            pid,
            "需要 Agent 自动编排分析流程，并通过 MCP 协议接入外部工单系统。",
        )
        client.post(f"/api/v1/projects/{pid}/requirements/analyze")
        d = client.post(f"/api/v1/projects/{pid}/ai-design/generate").json()
        assert "agent" in d["capabilities"]
        assert "workflow" in d["capabilities"]
        assert "tool" in d["capabilities"]
        assert "mcp" in d["capabilities"]
        assert "MCP" in d["tool_strategy"]
        assert "Human-in-the-loop" in d["agent_strategy"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_generate_ai_design_idempotent(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        first = client.post(f"/api/v1/projects/{pid}/ai-design/generate").json()
        second = client.post(f"/api/v1/projects/{pid}/ai-design/generate").json()
        assert second["id"] == first["id"]
        assert second["capabilities"] == first["capabilities"]
        assert second["model_strategy"] == first["model_strategy"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- GET / PUT ------------------------------------------------------------


def test_get_ai_design_empty_before_generate(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.get(f"/api/v1/projects/{pid}/ai-design")
        assert resp.status_code == 200
        assert resp.json() is None
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_update_ai_design_fields(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        client.post(f"/api/v1/projects/{pid}/ai-design/generate")
        resp = client.put(
            f"/api/v1/projects/{pid}/ai-design",
            json={"model_strategy": "统一使用企业自有模型网关", "capabilities": ["llm", "rag"]},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["model_strategy"] == "统一使用企业自有模型网关"
        assert body["capabilities"] == ["llm", "rag"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_update_ai_design_missing_404(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.put(f"/api/v1/projects/{pid}/ai-design", json={"model_strategy": "x"})
        assert resp.status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_ai_design_project_not_found(client: TestClient) -> None:
    resp = client.post("/api/v1/projects/nope/ai-design/generate")
    assert resp.status_code == 404

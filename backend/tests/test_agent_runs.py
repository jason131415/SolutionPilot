import uuid

from fastapi.testclient import TestClient

from app.agents.base_agent import load_prompt


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"AgentTest-{uuid.uuid4().hex[:8]}"}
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


# ---- prompt files (spec §17: prompts live in files, not services) ----------


def test_prompt_files_exist() -> None:
    for version in ["requirement/v1", "clarification/v1", "solution/v11", "review/v1"]:
        content = load_prompt(version)
        assert content.strip(), f"{version} empty"
        assert "JSON" in content or "json" in content


# ---- agent run audit (spec §12.1) ------------------------------------------


def test_analyze_records_fallback_agent_run(client: TestClient) -> None:
    """Without LLM_API_KEY the agent explicitly falls back to the rule engine
    and the AgentRun is recorded as fallback (no fake AI success, §17.1)."""
    pid = _make_project(client)
    try:
        _add_input(client, pid, SAMPLE_CONTENT)
        resp = client.post(f"/api/v1/projects/{pid}/requirements/analyze")
        assert resp.status_code == 201
        created = resp.json()
        assert len(created) >= 1

        runs = client.get(f"/api/v1/projects/{pid}/agent-runs").json()
        assert len(runs) == 1
        run = runs[0]
        assert run["agent_name"] == "requirement"
        assert run["prompt_version"] == "requirement/v1"
        assert run["status"] == "fallback"  # explicit, not fake success
        assert run["project_id"] == pid
        assert run["task"]
        # audit fields present (§12.1)
        for field in ["tokens_in", "tokens_out", "latency_ms", "model", "output", "input_context"]:
            assert field in run
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_agent_run_list_newest_first_and_delete(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _add_input(client, pid, SAMPLE_CONTENT)
        client.post(f"/api/v1/projects/{pid}/requirements/analyze")
        client.post(f"/api/v1/projects/{pid}/requirements/analyze")
        runs = client.get(f"/api/v1/projects/{pid}/agent-runs").json()
        assert len(runs) == 2
        assert runs[0]["created_at"] >= runs[1]["created_at"]

        run_id = runs[1]["id"]
        got = client.get(f"/api/v1/projects/{pid}/agent-runs/{run_id}").json()
        assert got["id"] == run_id
        assert client.delete(f"/api/v1/projects/{pid}/agent-runs/{run_id}").status_code == 204
        assert len(client.get(f"/api/v1/projects/{pid}/agent-runs").json()) == 1
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_manual_agent_run_endpoint(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _add_input(client, pid, SAMPLE_CONTENT)
        resp = client.post(f"/api/v1/projects/{pid}/agents/requirement/run")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)
        runs = client.get(f"/api/v1/projects/{pid}/agent-runs").json()
        assert len(runs) == 1
        assert runs[0]["status"] == "fallback"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_agent_run_404(client: TestClient) -> None:
    pid = _make_project(client)
    other = _make_project(client)
    try:
        _add_input(client, pid, SAMPLE_CONTENT)
        client.post(f"/api/v1/projects/{pid}/requirements/analyze")
        run_id = client.get(f"/api/v1/projects/{pid}/agent-runs").json()[0]["id"]
        # cross-project 404
        assert client.get(f"/api/v1/projects/{other}/agent-runs/{run_id}").status_code == 404
        assert client.delete(f"/api/v1/projects/{other}/agent-runs/{run_id}").status_code == 404
        assert client.get("/api/v1/projects/nope/agent-runs").status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid}")
        client.delete(f"/api/v1/projects/{other}")

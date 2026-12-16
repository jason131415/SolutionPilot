import uuid

from fastapi.testclient import TestClient


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"SolAgent-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _seed(client: TestClient, pid: str) -> None:
    client.post(
        f"/api/v1/projects/{pid}/inputs",
        json={
            "title": "source",
            "content": (
                "客户需要企业级 AI 知识助手，覆盖 5000 名员工。\n"
                "支持内部知识问答与文档检索，集成 SharePoint、Confluence、ERP、CRM。\n"
                "需要权限控制，私有化部署，数据不出域。"
            ),
            "source": "customer",
        },
    )
    client.post(f"/api/v1/projects/{pid}/requirements/analyze")


def test_solution_generate_goes_through_agent(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _seed(client, pid)
        resp = client.post(f"/api/v1/projects/{pid}/solution/generate")
        assert resp.status_code == 200, resp.text[:300]
        body = resp.json()
        assert body["blueprint"]["id"]
        assert isinstance(body["components"], list) and len(body["components"]) > 0

        # fallback path records a solution AgentRun (explicit, auditable)
        runs = client.get(f"/api/v1/projects/{pid}/agent-runs").json()
        solution_runs = [r for r in runs if r["agent_name"] == "solution"]
        assert len(solution_runs) >= 1
        run = solution_runs[0]
        assert run["status"] == "fallback"
        assert run["prompt_version"] == "solution/v11"

        # dashboard exposes new per-project counts
        dash = client.get("/api/v1/dashboard/overview").json()
        row = next(p for p in dash["projects"] if p["id"] == pid)
        for field in ["components", "adrs", "documents", "agent_runs", "has_poc", "has_delivery"]:
            assert field in row, field
        assert row["agent_runs"] >= 1
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_solution_generate_blocked_without_requirements(client: TestClient) -> None:
    """Sprint 66 硬闸门：需求为 0 时拒绝生成蓝图（LLM 无米也开编的误导防线）。

    实测动机：test/1111 空输入跑流水线，requirement 诚实返回 0 条，
    solution 仍让 LLM 编出 8 组件蓝图 + review 42 分的空洞方案。
    """
    pid = _make_project(client)
    try:
        resp = client.post(f"/api/v1/projects/{pid}/solution/generate")
        assert resp.status_code == 422, resp.text[:300]
        assert "需求" in resp.json()["detail"]
        # 闸门在 LLM 调用之前 → 无 solution AgentRun 落库、无蓝图/组件产出
        runs = client.get(f"/api/v1/projects/{pid}/agent-runs").json()
        assert not [r for r in runs if r["agent_name"] == "solution"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_solution_agent_idempotent_regenerate(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _seed(client, pid)
        first = client.post(f"/api/v1/projects/{pid}/solution/generate").json()
        comps_1 = len(first["components"])
        second = client.post(f"/api/v1/projects/{pid}/solution/generate").json()
        # rule engine dedupes by component name -> no new components
        assert len(second["created_components"]) == 0
        assert len(second["components"]) >= comps_1
        runs = client.get(f"/api/v1/projects/{pid}/agent-runs").json()
        assert sum(1 for r in runs if r["agent_name"] == "solution") == 2
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_dashboard_stats_extended(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _seed(client, pid)
        dash = client.get("/api/v1/dashboard/overview").json()
        for key in [
            "total_projects",
            "active_projects",
            "confirmed_requirements",
            "open_clarifications",
            "critical_risks",
            "avg_review_score",
            "total_adrs",
            "total_agent_runs",
            "total_documents",
        ]:
            assert key in dash["stats"], key
    finally:
        client.delete(f"/api/v1/projects/{pid}")

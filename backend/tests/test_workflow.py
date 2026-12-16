import uuid

from fastapi.testclient import TestClient

from app.services import jobs as jobs_service


def _submit_and_run(client: TestClient, pid: str, query: str = "") -> dict:
    """POST /workflow/run (202), drive the executor, return the finished job."""
    resp = client.post(f"/api/v1/projects/{pid}/workflow/run{query}")
    assert resp.status_code == 202, resp.text[:300]
    job_id = resp.json()["job_id"]
    jobs_service._execute_job(job_id)
    return client.get(f"/api/v1/projects/{pid}/jobs/{job_id}").json()


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"WF-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _seed_input(client: TestClient, pid: str) -> None:
    resp = client.post(
        f"/api/v1/projects/{pid}/inputs",
        json={
            "title": "客户输入",
            "content": "构建智能客服系统，支持多轮对话与知识库问答，私有化部署，与CRM集成，P95响应低于2秒。",
            "source": "other",
        },
    )
    assert resp.status_code == 201, resp.text[:300]


def test_workflow_run_full_pipeline(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _seed_input(client, pid)
        body = _submit_and_run(client, pid)
        assert body["status"] == "completed", body
        result = body["result"]
        assert result["project_id"] == pid
        assert result["overall"] == "completed", result
        assert set(result["steps"].keys()) == {
            "requirement", "clarification", "risks", "solution",
            "ai_design", "review", "poc", "delivery",
        }
        for step, info in result["steps"].items():
            assert info["status"] == "ok", (step, info)
            assert info["elapsed_ms"] >= 0
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_workflow_idempotent_rerun(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _seed_input(client, pid)
        _submit_and_run(client, pid)
        second = _submit_and_run(client, pid)
        assert second["status"] == "completed", second
        result = second["result"]
        assert result["overall"] == "completed"
        # rerun must not duplicate: requirement/solution new counts drop to 0
        assert "新增 0 条需求" in result["steps"]["requirement"]["detail"]
        assert "新增 0 条澄清" in result["steps"]["clarification"]["detail"]
        assert "新增 0" in result["steps"]["solution"]["detail"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_workflow_subset_and_unknown_step(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _seed_input(client, pid)
        body = _submit_and_run(client, pid, "?steps=risks,ai_design")
        assert body["status"] == "completed", body
        assert set(body["result"]["steps"].keys()) == {"risks", "ai_design"}
        bad = client.post(f"/api/v1/projects/{pid}/workflow/run?steps=magic")
        assert bad.status_code == 422
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_workflow_gates_generators_without_requirements(client: TestClient) -> None:
    """Sprint 66 硬闸门：需求 0 时内容生成器拒绝开工，review（质检器）照常。

    空项目全流水线：requirement 诚实返回 0 条后，solution/ai_design 必须 error
    （防 LLM 空输入编方案），detail 带可执行引导。

    R2-SOL-02 Final Boundary：poc/delivery 的正式放行完整性门禁在生成器**之前**
    求值。空项目没有 Blueprint（no_solution），因此 poc/delivery 现在确定性地
    ``blocked``（formally_releasable=False，detail 指示 no_solution），而不是深
    入生成器后再 error——关键不变量是它们**绝不运行、绝不产出正式结果**；旧预期
    依赖“无方案也能走到生成器”的路径，属于本轮明确禁止的隐含放行，故更新。
    """
    pid = _make_project(client)
    try:
        body = _submit_and_run(client, pid)
        result = body["result"]
        assert result["overall"] == "partial"
        for step in ["solution", "ai_design"]:
            info = result["steps"][step]
            assert info["status"] == "error", (step, info)
            assert "暂无已识别需求" in info["detail"], step
            assert info["error_type"] == "agent", step
        for step in ["poc", "delivery"]:
            info = result["steps"][step]
            assert info["status"] == "blocked", (step, info)
            assert info["formally_releasable"] is False, (step, info)
            assert "no_solution" in info["detail"], (step, info)
        # review 是质检器：对空方案如实评审，不被拦截
        assert result["steps"]["review"]["status"] == "ok"
        # requirement/clarification/risks 对空输入如实产出 0 条
        for step in ["requirement", "clarification", "risks"]:
            assert result["steps"][step]["status"] == "ok", step
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_workflow_missing_project(client: TestClient) -> None:
    assert client.post("/api/v1/projects/nope/workflow/run").status_code == 404

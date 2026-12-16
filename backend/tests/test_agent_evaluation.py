import uuid

from fastapi.testclient import TestClient


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"EvalTest-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _seed(client: TestClient, pid: str, fixture: str) -> None:
    client.post(
        f"/api/v1/projects/{pid}/requirements/analyze",
    )
    client.post(f"/api/v1/projects/{pid}/solution/generate")
    client.post(f"/api/v1/projects/{pid}/ai-design/generate", json={})
    client.post(f"/api/v1/projects/{pid}/poc/generate")
    client.post(f"/api/v1/projects/{pid}/delivery/generate")
    resp = client.post(f"/api/v1/projects/{pid}/agents/evaluate", json={"fixture": fixture})
    assert resp.status_code == 200, resp.text[:300]


def test_fixtures_exist(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        fx = client.get(f"/api/v1/projects/{pid}/agents/evaluation-fixtures").json()
        for name in [
            "simple_ai_assistant",
            "enterprise_rfp",
            "incomplete_requirement",
            "conflicting_requirement",
        ]:
            assert name in fx, name
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_evaluate_simple_ai_assistant(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.post(
            f"/api/v1/projects/{pid}/agents/evaluate",
            json={"fixture": "simple_ai_assistant"},
        )
        assert resp.status_code == 200, resp.text[:300]
        body = resp.json()
        m = body["metrics"]
        # A10: evaluation runs isolated from the caller's project
        assert body["isolated"] is True
        # schema-valid structured output in fallback mode (measured, not fixed)
        assert m["schema_validity"] == 100.0
        # rule engine must recall at least half of the gold requirements
        assert m["requirement_recall"] >= 40.0, m
        # dedupe by title keeps duplicate rate low
        assert m["duplicate_rate"] == 0.0
        # rule engine derives from inputs only -> no hallucination
        assert m["hallucination_rate"] == 0.0
        # metrics keys per spec §21
        for key in [
            "schema_validity",
            "requirement_recall",
            "duplicate_rate",
            "hallucination_rate",
            "clarification_relevance",
            "reviewer_finding_quality",
        ]:
            assert key in m, key
        # 3 agent runs recorded inside the evaluation (requirement/clarification/review)
        runs = body["runs"]
        assert {r["agent"] for r in runs} == {"requirement", "clarification", "review"}
        assert all(r["status"] == "fallback" for r in runs)
        # A10: the caller's project stays untouched (no agent runs, no requirements)
        assert client.get(f"/api/v1/projects/{pid}/agent-runs").json() == []
        assert client.get(f"/api/v1/projects/{pid}/requirements").json() == []
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_evaluate_explicit_gold(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        client.post(
            f"/api/v1/projects/{pid}/inputs",
            json={"title": "s", "content": "需要知识问答与权限控制", "source": "customer"},
        )
        resp = client.post(
            f"/api/v1/projects/{pid}/agents/evaluate",
            json={"gold_requirements": ["知识问答", "权限控制"]},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["fixture"] is None
        assert body["gold_counts"]["requirements"] == 2
        assert "requirement_recall" in body["metrics"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_evaluate_unknown_fixture(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.post(
            f"/api/v1/projects/{pid}/agents/evaluate", json={"fixture": "nope"}
        )
        assert resp.status_code == 422
    finally:
        client.delete(f"/api/v1/projects/{pid}")

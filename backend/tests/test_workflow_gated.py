"""A11 regression: gated pipeline runs persist state and stop for confirmation.

Sprint 50 (P0-4): /start and /advance return 202 + a background job — each
step runs its LLM off the request. TestClient's portal cancels fire-and-forget
tasks (Sprint 38), so these tests drive `jobs_service._execute_job(job_id)`
synchronously, the same code path the executor runs in production.
"""
import uuid

from fastapi.testclient import TestClient

from app.services import jobs as jobs_service


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"GateTest-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _gated_run_id(client: TestClient, pid: str) -> str:
    return client.get(f"/api/v1/projects/{pid}/workflow/runs").json()[0]["id"]


def test_gated_run_starts_and_waits_for_confirmation(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        client.post(
            f"/api/v1/projects/{pid}/inputs",
            json={"title": "s", "content": "需要知识问答与权限控制", "source": "customer"},
        )
        resp = client.post(f"/api/v1/projects/{pid}/workflow/start?steps=requirement,risks")
        assert resp.status_code == 202, resp.text[:300]
        created = resp.json()
        assert created["job_id"]
        # drive the step execution (TestClient cancels fire-and-forget tasks)
        jobs_service._execute_job(created["job_id"])

        runs = client.get(f"/api/v1/projects/{pid}/workflow/runs").json()
        run = runs[0]
        assert run["mode"] == "gated"
        assert run["steps"] == ["requirement", "risks"]
        # first step executed, run stops awaiting human confirmation
        assert run["status"] == "awaiting_confirm"
        assert run["current_step_index"] == 0
        assert run["step_results"]["requirement"]["status"] == "ok"

        # advance: confirm requirement, execute risks -> completed (last step)
        adv = client.post(f"/api/v1/projects/{pid}/workflow/runs/{run['id']}/advance")
        assert adv.status_code == 202, adv.text[:300]
        jobs_service._execute_job(adv.json()["job_id"])

        run2 = client.get(f"/api/v1/projects/{pid}/workflow/runs").json()[0]
        assert run2["status"] == "completed"
        assert run2["current_step_index"] == 1
        assert "risks" in run2["step_results"]

        # advancing a completed run is rejected (409)
        again = client.post(f"/api/v1/projects/{pid}/workflow/runs/{run['id']}/advance")
        assert again.status_code == 409
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_gated_run_unknown_step_422(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.post(f"/api/v1/projects/{pid}/workflow/start?steps=requirement,bogus")
        assert resp.status_code == 422
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_gated_run_advance_wrong_project_404(client: TestClient) -> None:
    pid_a = _make_project(client)
    pid_b = _make_project(client)
    try:
        started = client.post(f"/api/v1/projects/{pid_a}/workflow/start?steps=requirement")
        assert started.status_code == 202
        run_id = _gated_run_id(client, pid_a)
        resp = client.post(
            f"/api/v1/projects/{pid_b}/workflow/runs/{run_id}/advance"
        )
        assert resp.status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid_a}")
        client.delete(f"/api/v1/projects/{pid_b}")

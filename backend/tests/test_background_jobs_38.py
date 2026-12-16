"""Sprint 38 — background job tests (long-running task async-ification).

Two layers:
- API contract: POST /workflow/run & /documents/generate-batch -> 202 + job_id,
  GET /jobs/{id} polling, cross-project 404.
- Executor: driven synchronously (`_execute_job`) because the TestClient portal
  cancels the fire-and-forget task; production runs the identical code path via
  run_job_async -> asyncio.to_thread.
"""
import uuid

from fastapi.testclient import TestClient

from app.services import jobs as jobs_service


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"JB-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


async def _noop_runner(job_id: str) -> None:
    """Replace run_job_async in API-contract tests so the TestClient portal
    never actually executes a job (it would run the whole pipeline per 202)."""


def _run_job(client: TestClient, pid: str, job_id: str) -> dict:
    jobs_service._execute_job(job_id)
    resp = client.get(f"/api/v1/projects/{pid}/jobs/{job_id}")
    assert resp.status_code == 200
    return resp.json()


# ---- API contract -----------------------------------------------------------


def test_workflow_run_returns_202_and_job_is_queryable(
    client: TestClient, monkeypatch
) -> None:
    monkeypatch.setattr(jobs_service, "run_job_async", _noop_runner)
    pid = _make_project(client)
    try:
        resp = client.post(f"/api/v1/projects/{pid}/workflow/run")
        assert resp.status_code == 202, resp.text[:300]
        body = resp.json()
        assert set(body.keys()) == {"job_id", "status"}
        job = client.get(f"/api/v1/projects/{pid}/jobs/{body['job_id']}")
        assert job.status_code == 200
        assert job.json()["project_id"] == pid
        assert job.json()["job_type"] == "workflow_run"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_generate_batch_returns_202_and_rejects_bad_types(
    client: TestClient, monkeypatch
) -> None:
    monkeypatch.setattr(jobs_service, "run_job_async", _noop_runner)
    pid = _make_project(client)
    try:
        resp = client.post(
            f"/api/v1/projects/{pid}/documents/generate-batch",
            json={"doc_types": ["requirement_analysis", "solution_proposal"]},
        )
        assert resp.status_code == 202, resp.text[:300]
        assert resp.json()["status"] == "pending"
        # empty list -> 422, unknown type -> 422, no payload fields -> 422
        assert (
            client.post(
                f"/api/v1/projects/{pid}/documents/generate-batch",
                json={"doc_types": []},
            ).status_code
            == 422
        )
        assert (
            client.post(
                f"/api/v1/projects/{pid}/documents/generate-batch",
                json={"doc_types": ["magic"]},
            ).status_code
            == 422
        )
        assert (
            client.post(
                f"/api/v1/projects/{pid}/documents/generate-batch",
                json={},
            ).status_code
            == 422
        )
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_job_lookup_scoped_to_project(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(jobs_service, "run_job_async", _noop_runner)
    pid = _make_project(client)
    other = _make_project(client)
    try:
        resp = client.post(f"/api/v1/projects/{pid}/workflow/run")
        job_id = resp.json()["job_id"]
        # same job id, different project -> 404
        assert (
            client.get(f"/api/v1/projects/{other}/jobs/{job_id}").status_code == 404
        )
        assert client.get(f"/api/v1/projects/{pid}/jobs/nope").status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid}")
        client.delete(f"/api/v1/projects/{other}")


def test_list_jobs_newest_first(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(jobs_service, "run_job_async", _noop_runner)
    pid = _make_project(client)
    try:
        ids = [
            client.post(f"/api/v1/projects/{pid}/workflow/run").json()["job_id"]
            for _ in range(3)
        ]
        listed = client.get(f"/api/v1/projects/{pid}/jobs").json()
        assert [j["id"] for j in listed][:3] == list(reversed(ids))
        assert all(j["project_id"] == pid for j in listed)
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- executor semantics -----------------------------------------------------


def test_executor_runs_workflow_to_completion(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(jobs_service, "run_job_async", _noop_runner)
    pid = _make_project(client)
    try:
        resp = client.post(f"/api/v1/projects/{pid}/workflow/run")
        job = _run_job(client, pid, resp.json()["job_id"])
        assert job["status"] == "completed", job
        assert job["progress"] == 100
        assert job["result"]["project_id"] == pid
        assert job["result"]["overall"] in ("completed", "partial")
        assert set(job["result"]["steps"].keys()) == {
            "requirement", "clarification", "risks", "solution",
            "ai_design", "review", "poc", "delivery",
        }
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_executor_documents_batch_completed(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(jobs_service, "run_job_async", _noop_runner)
    from app.agents.document_agent import DocumentAgent

    monkeypatch.setattr(
        DocumentAgent,
        "run_document",
        lambda self, db, project_id, task, input_context: ("success", "内容" * 60, None),
    )
    pid = _make_project(client)
    try:
        resp = client.post(
            f"/api/v1/projects/{pid}/documents/generate-batch",
            json={"doc_types": ["requirement_analysis", "solution_proposal"]},
        )
        job = _run_job(client, pid, resp.json()["job_id"])
        assert job["status"] == "completed", job
        assert len(job["result"]["generated"]) == 2
        assert {g["doc_type"] for g in job["result"]["generated"]} == {
            "requirement_analysis",
            "solution_proposal",
        }
        assert all(g["verification_status"] in ("verified", "pending") for g in job["result"]["generated"])
        assert job["message"] == "完成"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_executor_failure_marks_job_failed(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(jobs_service, "run_job_async", _noop_runner)
    from app.agents.document_agent import DocumentAgent

    def boom(self, db, project_id, task, input_context):
        raise RuntimeError("LLM 爆炸")

    monkeypatch.setattr(DocumentAgent, "run_document", boom)
    pid = _make_project(client)
    try:
        resp = client.post(
            f"/api/v1/projects/{pid}/documents/generate-batch",
            json={"doc_types": ["requirement_analysis"]},
        )
        job = _run_job(client, pid, resp.json()["job_id"])
        assert job["status"] == "failed", job
        assert job["error"] and "RuntimeError" in job["error"]
        assert job["result"] is None
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_interrupt_stale_jobs_flips_running(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(jobs_service, "run_job_async", _noop_runner)
    pid = _make_project(client)
    try:
        resp = client.post(f"/api/v1/projects/{pid}/workflow/run")
        job_id = resp.json()["job_id"]
        # force the row into `running` (as a crash would leave it)
        job = jobs_service.get_job(
            jobs_service.SessionLocal(), pid, job_id
        )
        assert job is not None
        with jobs_service.SessionLocal() as db:
            db.execute(
                jobs_service.update(jobs_service.BackgroundJob)
                .where(jobs_service.BackgroundJob.id == job_id)
                .values(status="running")
            )
            db.commit()
        n = jobs_service.interrupt_stale_jobs()
        assert n >= 1
        with jobs_service.SessionLocal() as db:
            fresh = db.get(jobs_service.BackgroundJob, job_id)
            assert fresh.status == "interrupted"
            assert fresh.message == "服务重启中断"
    finally:
        client.delete(f"/api/v1/projects/{pid}")

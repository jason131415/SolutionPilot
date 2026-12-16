"""Sprint 48: background-job bounds (P1-10) and zombie-pending handling (P1-11).

Before this sprint every POST spawned an executor unconditionally: N concurrent
jobs each held one pool connection for their whole LLM-driven lifetime (~40 of
them starved every web request), `asyncio.create_task(...)` was dropped so the
loop could GC the task mid-flight, and a transient DB failure in the executor's
pre-section stranded the row at `pending` forever.
"""
import asyncio
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.background_job import BackgroundJob
from app.services import jobs as jobs_service


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"Jobs48-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _submit_batch(client: TestClient, pid: str):
    return client.post(
        f"/api/v1/projects/{pid}/documents/generate-batch",
        json={"doc_types": ["risk_register"]},
    )


@pytest.fixture()
def _no_kick(monkeypatch):
    """Jobs stay `pending`: admission control is what is under test, not the
    runners (they would execute and drain the active count)."""
    monkeypatch.setattr(jobs_service, "kick", lambda job_id: None)


# ---- P1-10: admission control -------------------------------------------------


def test_per_project_active_cap_returns_429(client: TestClient, _no_kick) -> None:
    settings = get_settings()
    assert settings.job_max_active_per_project >= 2
    pid = _make_project(client)
    try:
        codes = [
            _submit_batch(client, pid).status_code
            for _ in range(settings.job_max_active_per_project)
        ]
        assert codes == [202] * settings.job_max_active_per_project, codes
        resp = _submit_batch(client, pid)
        assert resp.status_code == 429, f"expected 429, got {resp.status_code}"
        assert "后台任务" in resp.json()["detail"] or "进行中" in resp.json()["detail"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_per_project_cap_does_not_block_other_projects(
    client: TestClient, monkeypatch, _no_kick
) -> None:
    monkeypatch.setattr(get_settings(), "job_max_active_per_project", 1)
    pid1, pid2 = _make_project(client), _make_project(client)
    try:
        assert _submit_batch(client, pid1).status_code == 202
        assert _submit_batch(client, pid1).status_code == 429
        assert _submit_batch(client, pid2).status_code == 202, (
            "one project's backlog must not throttle another project"
        )
    finally:
        client.delete(f"/api/v1/projects/{pid1}")
        client.delete(f"/api/v1/projects/{pid2}")


def test_global_pending_cap_returns_429(client: TestClient, monkeypatch, _no_kick) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "job_max_pending_global", 2)
    monkeypatch.setattr(settings, "job_max_active_per_project", 99)
    pid = _make_project(client)
    try:
        assert _submit_batch(client, pid).status_code == 202
        assert _submit_batch(client, pid).status_code == 202
        resp = _submit_batch(client, pid)
        assert resp.status_code == 429
        assert "队列已满" in resp.json()["detail"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- P1-10: strong task reference + executor semaphore ------------------------


def test_kick_keeps_a_strong_reference_until_done(monkeypatch) -> None:
    """A fire-and-forget task nobody references can be GC-cancelled mid-flight.
    kick() must hold it in _IN_FLIGHT until the done callback fires."""

    async def main() -> None:
        started = asyncio.Event()
        release = asyncio.Event()

        async def fake_run(job_id: str) -> None:
            started.set()
            await release.wait()

        monkeypatch.setattr(jobs_service, "run_job_async", fake_run)
        jobs_service._IN_FLIGHT.clear()
        jobs_service.kick("job-ref-test")
        await asyncio.wait_for(started.wait(), timeout=2)
        assert len(jobs_service._IN_FLIGHT) == 1, "task not referenced — GC food"
        release.set()
        await asyncio.wait_for(
            asyncio.gather(*list(jobs_service._IN_FLIGHT)), timeout=2
        )

    asyncio.run(main())
    assert not jobs_service._IN_FLIGHT, "done callback must release the reference"


def test_executor_semaphore_serializes_execution(monkeypatch) -> None:
    """Two concurrent run_job_async calls must not execute at once when the
    concurrency budget is 1 — the semaphore, not the admission count, is the
    hard bound."""
    settings = get_settings()
    monkeypatch.setattr(settings, "job_max_concurrency", 1)
    jobs_service._EXECUTOR_SLOTS = None  # force re-creation with the new budget

    async def main() -> int:
        active = 0
        peak = 0

        def fake_execute(job_id: str) -> None:
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            time.sleep(0.05)
            active -= 1

        monkeypatch.setattr(jobs_service, "_execute_job", fake_execute)
        await asyncio.gather(
            jobs_service.run_job_async("sem-a"), jobs_service.run_job_async("sem-b")
        )
        return peak

    try:
        assert asyncio.run(main()) == 1, "jobs executed concurrently despite the cap"
    finally:
        jobs_service._EXECUTOR_SLOTS = None  # restore default for other tests


# ---- P1-11: zombie pending -----------------------------------------------------


def _insert_job(pid: str, status: str) -> str:
    db = SessionLocal()
    try:
        job = BackgroundJob(
            project_id=pid, job_type="documents_generate", status=status, payload={}
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        return job.id
    finally:
        db.close()


def test_interrupt_stale_jobs_flips_pending_too(client: TestClient) -> None:
    """A pending row at startup is orphaned by definition (single worker: no
    dispatcher survived the restart) — it must not poll forever."""
    pid = _make_project(client)
    try:
        pending_id = _insert_job(pid, "pending")
        running_id = _insert_job(pid, "running")
        flipped = jobs_service.interrupt_stale_jobs()
        assert flipped >= 2
        db = SessionLocal()
        try:
            assert db.get(BackgroundJob, pending_id).status == "interrupted"
            assert db.get(BackgroundJob, running_id).status == "interrupted"
        finally:
            db.close()
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_pre_dispatch_db_failure_marks_failed_not_pending(client: TestClient) -> None:
    """The executor's get/commit pre-section used to sit outside the try: a
    transient failure there stranded the row at `pending`. `_mark_failed_fresh_session`
    is the net; exercise it directly against a real pending row."""
    pid = _make_project(client)
    try:
        job_id = _insert_job(pid, "pending")
        jobs_service._mark_failed_fresh_session(job_id, ValueError("simulated outage"))
        db = SessionLocal()
        try:
            job = db.get(BackgroundJob, job_id)
            assert job.status == "failed", f"zombie pending survived: {job.status}"
            assert "simulated outage" in (job.error or "")
        finally:
            db.close()
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_execute_job_survives_a_broken_session_factory(
    client: TestClient, monkeypatch
) -> None:
    """With SessionLocal itself raising (DB down), _execute_job must return
    quietly — the startup sweep owns the residue."""
    pid = _make_project(client)
    try:
        job_id = _insert_job(pid, "pending")

        class _BrokenSession:
            def __call__(self):
                raise RuntimeError("database is down")

        monkeypatch.setattr(jobs_service, "SessionLocal", _BrokenSession())
        jobs_service._execute_job(job_id)  # must not raise
    finally:
        client.delete(f"/api/v1/projects/{pid}")

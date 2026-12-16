"""Sprint 27 D1 fix (workbuddy P1-1 / P1-2): race-safety of gate state sync.

Two adversarial scenarios that the serial self-check could not catch:

- concurrent first observation on a brand-new project must not 500 (no
  UniqueViolation bubbling up) and must leave exactly one baseline row;
- concurrent 阻断 -> 通过 transitions must notify exactly once.
"""

import threading
import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.project import Project
from app.models.project_gate_state import ProjectGateState
from app.services import gate_notify


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"ConcurTest-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _blocked_health(pid: str) -> dict:
    return {
        "gate": {"passed": False, "blocked_by": ["需求完整度不足", "交付计划未确认"]},
        "score": 35,
        "level": "注意",
        "project_id": pid,
    }


def _passed_health(pid: str) -> dict:
    return {
        "gate": {"passed": True, "blocked_by": []},
        "score": 95,
        "level": "健康",
        "project_id": pid,
    }


def _run_concurrent(project: Project, health_factory, n: int) -> list:
    """Run n threads, each with its own session, calling sync_gate_notification."""
    results: list = []

    def worker() -> None:
        db: Session = SessionLocal()
        try:
            ok = gate_notify.sync_gate_notification(db, project, health_factory(project.id))
            results.append(("ok", ok))
        except Exception as exc:  # noqa: BLE001 — surface any race as a failure
            results.append(("exc", type(exc).__name__, str(exc)))
        finally:
            db.close()

    threads = [threading.Thread(target=worker) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


def test_concurrent_first_observation_no_500_single_row(client: TestClient, monkeypatch) -> None:
    """N concurrent first reads on a new project: no exception, exactly one
    baseline row, zero notifications."""
    settings = get_settings()
    monkeypatch.setattr(settings, "feishu_webhook_url", "http://webhook.invalid/")
    sent: list[str] = []
    monkeypatch.setattr(
        gate_notify.notifications, "send_feishu_message", lambda text: sent.append(text) or True
    )

    pid = _make_project(client)
    try:
        db: Session = SessionLocal()
        try:
            project = db.get(Project, pid)
        finally:
            db.close()
        assert project is not None

        results = _run_concurrent(project, _blocked_health, n=8)
        assert all(r[0] == "ok" for r in results), results  # no 500 / no IntegrityError

        db = SessionLocal()
        try:
            rows = db.query(ProjectGateState).filter(ProjectGateState.project_id == pid).all()
            assert len(rows) == 1, len(rows)  # exactly one baseline row
            assert rows[0].gate_passed is False
        finally:
            db.close()
        assert sent == []  # first observation must not notify
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_concurrent_transition_notifies_exactly_once(client: TestClient, monkeypatch) -> None:
    """N concurrent 阻断 -> 通过 reads: exactly one notification."""
    settings = get_settings()
    monkeypatch.setattr(settings, "feishu_webhook_url", "http://webhook.invalid/")
    sent: list[str] = []
    monkeypatch.setattr(
        gate_notify.notifications, "send_feishu_message", lambda text: sent.append(text) or True
    )

    pid = _make_project(client)
    try:
        db: Session = SessionLocal()
        try:
            project = db.get(Project, pid)
            gate_notify.sync_gate_notification(db, project, _blocked_health(pid))  # baseline
        finally:
            db.close()

        results = _run_concurrent(project, _passed_health, n=8)
        assert all(r[0] == "ok" for r in results), results
        assert len(sent) == 1, len(sent)  # exactly once despite 8 concurrent callers

        db = SessionLocal()
        try:
            state = db.get(ProjectGateState, pid)
            assert state is not None and state.gate_passed is True
        finally:
            db.close()
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_concurrent_mixed_first_and_transition(client: TestClient, monkeypatch) -> None:
    """Mixed workload on a fresh project: N concurrent reads with the SAME
    computed gate value (the real API recomputes gate per request, so same
    data => same value; this mirrors several tabs/users opening the project
    page at once). One caller claims the baseline via INSERT ON CONFLICT and
    does not notify; the rest see no transition. Never 500, exactly one row,
    zero notifications.

    Known boundary (recorded in REPORT/Sprint27 doc): if two concurrent
    requests ever compute DIFFERENT gate values (possible only if the
    underlying data changes between the two computations, e.g. a long-running
    calculation or an external mutation mid-flight), each real state flip is
    notified — the persisted state always reflects the latest observation, so
    the notification stream equals the actual transition sequence."""
    settings = get_settings()
    monkeypatch.setattr(settings, "feishu_webhook_url", "http://webhook.invalid/")
    sent: list[str] = []
    monkeypatch.setattr(
        gate_notify.notifications, "send_feishu_message", lambda text: sent.append(text) or True
    )

    pid = _make_project(client)
    try:
        db: Session = SessionLocal()
        try:
            project = db.get(Project, pid)
        finally:
            db.close()

        results = _run_concurrent(project, _passed_health, n=6)
        assert all(r[0] == "ok" for r in results), results  # never 500

        db = SessionLocal()
        try:
            rows = db.query(ProjectGateState).filter(ProjectGateState.project_id == pid).all()
            assert len(rows) == 1, len(rows)
            assert rows[0].gate_passed is True
        finally:
            db.close()
        assert sent == []  # first observation must not notify
    finally:
        client.delete(f"/api/v1/projects/{pid}")

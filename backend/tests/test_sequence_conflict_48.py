"""Sprint 48 (P0-3): the three sequence sites 36C missed now have unique
constraints + explicit 409 (plan b), never silent duplicates.

Sites: change_requests.code (per project), poc_test_cases.code (per PoC),
requirement_versions.(requirement_id, version). Each test forces the
read-then-write to recompute an already-used value (simulating a concurrent
writer that landed between the max() read and the insert), exactly like
test_sequence_conflict_36c.py.
"""
import uuid

from fastapi.testclient import TestClient

from app.core.database import SessionLocal


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"Seq48-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _make_requirement(client: TestClient, pid: str) -> str:
    resp = client.post(
        f"/api/v1/projects/{pid}/requirements",
        json={"title": "被变更的需求", "category": "functional", "priority": "P1"},
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _make_cr(client: TestClient, pid: str, **overrides) -> str:
    payload = {"title": f"变更 {uuid.uuid4().hex[:6]}", "change_type": "other"}
    payload.update(overrides)
    resp = client.post(f"/api/v1/projects/{pid}/changes", json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


# ---- change_requests.code ----------------------------------------------------


def test_create_change_request_collision_409_not_500(
    client: TestClient, monkeypatch
) -> None:
    pid = _make_project(client)
    first = _make_cr(client, pid)
    assert first  # CR-001 created

    # Force the numbering to recompute CR-001 — a concurrent create landed
    # between the max() read and the insert.
    import app.services.change_management as svc

    monkeypatch.setattr(svc, "_next_cr_code", lambda db, project_id: "CR-001")
    resp = client.post(
        f"/api/v1/projects/{pid}/changes",
        json={"title": "并发变更", "change_type": "other"},
    )
    assert resp.status_code == 409, f"expected 409, got {resp.status_code}: {resp.text}"
    assert "序号并发冲突" in resp.json()["detail"]

    # the failed session rolled back: a fresh create still works
    monkeypatch.undo()
    second = _make_cr(client, pid)
    assert second
    codes = [c["code"] for c in client.get(f"/api/v1/projects/{pid}/changes").json()]
    assert codes.count("CR-001") == 1, f"silent duplicate slipped in: {codes}"


def test_cr_code_four_digit_boundary_uses_numeric_max(client: TestClient) -> None:
    """CR-999 + CR-1000 present: string max picks CR-999 (deterministic
    collision); the numeric-max fix yields CR-1001."""
    from app.models.change_request import ChangeRequest

    pid = _make_project(client)
    db = SessionLocal()
    try:
        for code in ("CR-999", "CR-1000"):
            db.add(
                ChangeRequest(
                    project_id=pid, code=code, title=f"边界 {code}",
                    change_type="other", status="proposed", changes=[],
                )
            )
        db.commit()
    finally:
        db.close()

    resp = client.post(
        f"/api/v1/projects/{pid}/changes",
        json={"title": "边界后的变更", "change_type": "other"},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["code"] == "CR-1001"


# ---- poc_test_cases.code ------------------------------------------------------


def _seed_poc_with_tc(pid: str) -> None:
    from app.models.poc import PoC, PoCTestCase

    db = SessionLocal()
    try:
        poc = PoC(project_id=pid, status="proposed")
        db.add(poc)
        db.flush()
        db.add(
            PoCTestCase(
                poc_id=poc.id, project_id=pid, code="TC-001",
                scenario="已存在场景", status="pending",
            )
        )
        db.commit()
    finally:
        db.close()


def test_create_test_case_collision_409_not_silent(
    client: TestClient, monkeypatch
) -> None:
    pid = _make_project(client)
    _seed_poc_with_tc(pid)

    import app.services.pocs as svc

    monkeypatch.setattr(svc, "_next_tc_number", lambda db, poc_id: 1)
    resp = client.post(
        f"/api/v1/projects/{pid}/poc/test-cases",
        json={"scenario": "新场景", "metric": "m", "target": "t"},
    )
    assert resp.status_code == 409, f"expected 409, got {resp.status_code}: {resp.text}"
    assert "序号并发冲突" in resp.json()["detail"]

    monkeypatch.undo()
    resp = client.post(
        f"/api/v1/projects/{pid}/poc/test-cases",
        json={"scenario": "新场景", "metric": "m", "target": "t"},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["code"] == "TC-002"


# ---- requirement_versions.(requirement_id, version) ---------------------------


def test_approve_change_snapshot_collision_409_audit_intact(
    client: TestClient, monkeypatch
) -> None:
    """Two CRs against the same requirement approved concurrently both compute
    version = max()+1. The loser's whole approval rolls back (409) — the audit
    chain never holds two snapshots with the same version."""
    pid = _make_project(client)
    req_id = _make_requirement(client, pid)
    changes = [{"field": "title", "new_value": f"新标题 {uuid.uuid4().hex[:6]}"}]

    cr1 = _make_cr(client, pid, change_type="requirement_modify",
                   target_requirement_id=req_id, changes=changes)
    resp = client.post(f"/api/v1/projects/{pid}/changes/{cr1}/approve")
    assert resp.status_code == 200, resp.text  # snapshot version 1 written

    cr2 = _make_cr(client, pid, change_type="requirement_modify",
                   target_requirement_id=req_id, changes=changes)

    # Simulate the interleave: cr2's approval computed the version BEFORE
    # cr1's snapshot committed.
    import app.services.change_management as svc

    monkeypatch.setattr(svc, "_next_version_number", lambda db, requirement_id: 1)
    resp = client.post(f"/api/v1/projects/{pid}/changes/{cr2}/approve")
    assert resp.status_code == 409, f"expected 409, got {resp.status_code}: {resp.text}"
    assert "版本快照并发冲突" in resp.json()["detail"]

    # rollback kept everything consistent: retry approves cleanly as version 2
    monkeypatch.undo()
    resp = client.post(f"/api/v1/projects/{pid}/changes/{cr2}/approve")
    assert resp.status_code == 200, resp.text

    versions = client.get(
        f"/api/v1/projects/{pid}/requirements/{req_id}/versions"
    ).json()
    nums = [v["version"] for v in versions]
    assert sorted(nums) == [1, 2], f"audit chain broken: {nums}"

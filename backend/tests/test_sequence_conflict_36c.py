"""Sprint 36C: sequence/version collisions surface as explicit 409, not 500.

Plan b (no retry): the unique constraints (`uq_requirements_project_code`,
`uq_adrs_project_code`, `uq_documents_project_type_version`) remain the backstop;
a collision must roll back and answer 409 with a human-readable detail instead of
leaking an IntegrityError 500. adrs.py / documents.py share the identical
try/except pattern; this file exercises the real single-insert path in
requirements.py (the one place a collision can be constructed through the API).
"""
import uuid

from fastapi.testclient import TestClient


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"SeqConflict-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def test_create_requirement_collision_409_not_500(
    client: TestClient, monkeypatch
) -> None:
    """Two creates computing the same RQ code -> IntegrityError -> 409."""
    pid = _make_project(client)
    base = {"title": "需求", "category": "functional", "priority": "P1"}

    first = client.post(f"/api/v1/projects/{pid}/requirements", json=base)
    assert first.status_code == 201
    assert first.json()["code"] == "RQ-001"

    # Force the read-then-write to recompute the SAME number, simulating a
    # concurrent create that landed between the max() read and the insert.
    import app.services.requirements as svc

    monkeypatch.setattr(svc, "_last_code_number", lambda db, project_id: 0)

    second = client.post(f"/api/v1/projects/{pid}/requirements", json=base)
    assert second.status_code == 409, f"expected 409, got {second.status_code}: {second.text}"
    assert "序号并发冲突" in second.json()["detail"]

    # the failed session rolled back: a fresh create still works
    monkeypatch.undo()
    third = client.post(f"/api/v1/projects/{pid}/requirements", json=base)
    assert third.status_code == 201
    assert third.json()["code"] == "RQ-002"


def test_four_digit_code_boundary_numeric_max(client: TestClient) -> None:
    """P3-2: with RQ-999 AND RQ-1000 present, string max would pick RQ-999 and
    the next create would deterministically collide (409, no self-heal under
    plan b). The numeric-max fix yields RQ-1001 instead."""
    from sqlalchemy import delete

    from app.core.database import SessionLocal
    from app.models.requirement import Requirement

    pid = _make_project(client)
    db = SessionLocal()
    try:
        db.execute(delete(Requirement).where(Requirement.project_id == pid))
        db.commit()
        for code in ("RQ-999", "RQ-1000"):
            db.add(
                Requirement(
                    project_id=pid,
                    code=code,
                    category="functional",
                    title=f"边界 {code}",
                    priority="P1",
                    source_type="manual",
                    confidence=1.0,
                    status="proposed",
                )
            )
        db.commit()

        resp = client.post(
            f"/api/v1/projects/{pid}/requirements",
            json={"title": "四位数之后", "category": "functional", "priority": "P1"},
        )
        assert resp.status_code == 201, f"expected 201, got {resp.status_code}: {resp.text}"
        assert resp.json()["code"] == "RQ-1001"
    finally:
        db.execute(delete(Requirement).where(Requirement.project_id == pid))
        db.commit()
        db.close()


def _seed_for_adrs(client: TestClient, pid: str) -> None:
    """Minimal seed: input -> requirements -> blueprint/components -> ai design."""
    client.post(
        f"/api/v1/projects/{pid}/inputs",
        json={
            "title": "source",
            "content": (
                "客户需要企业级 AI 知识助手，覆盖 5000 名员工，私有化部署，"
                "要求数据不出域，集成 SharePoint、Confluence、ERP、CRM。"
            ),
            "source": "customer",
        },
    )
    assert client.post(f"/api/v1/projects/{pid}/requirements/analyze").status_code in (200, 201)
    resp = client.post(f"/api/v1/projects/{pid}/solution/generate")
    assert resp.status_code == 200, resp.text[:200]
    assert client.post(f"/api/v1/projects/{pid}/ai-design/generate", json={}).status_code == 200


def _code_number(code: str) -> int:
    return int(code.split("-")[1])


def test_adr_generate_continues_after_existing_codes(client: TestClient) -> None:
    """P1 regression: 'ADR-' is a 4-char prefix — substring(code,4) yields '-001'
    (cast -> -1) so the first new ADR was ADR-000 and the next collided with an
    existing ADR-001 (409, no self-heal). With split_part the numbering must
    continue from ADR-008 and never 409."""
    from sqlalchemy import delete

    from app.core.database import SessionLocal
    from app.models.adr import ArchitectureDecision

    pid = _make_project(client)
    _seed_for_adrs(client, pid)
    db = SessionLocal()
    try:
        db.execute(delete(ArchitectureDecision).where(ArchitectureDecision.project_id == pid))
        for i in range(1, 8):
            db.add(
                ArchitectureDecision(
                    project_id=pid,
                    code=f"ADR-{i:03d}",
                    title=f"既有决策 {i}",
                )
            )
        db.commit()

        resp = client.post(f"/api/v1/projects/{pid}/adrs/generate")
        assert resp.status_code == 201, f"expected 201, got {resp.status_code}: {resp.text}"
        codes = [a["code"] for a in resp.json()]
        assert codes, "expected generated ADRs"
        assert all(_code_number(c) > 7 for c in codes), f"expected continuation >7, got {codes}"
        assert "ADR-000" not in codes
        assert len(set(codes)) == len(codes), "duplicate codes in batch"
    finally:
        db.execute(delete(ArchitectureDecision).where(ArchitectureDecision.project_id == pid))
        db.commit()
        db.close()


def test_adr_four_digit_boundary_numeric_max(client: TestClient) -> None:
    """P1 + P3-2 symmetric case: ADR-999 + ADR-1000 present -> next is ADR-1001."""
    from sqlalchemy import delete

    from app.core.database import SessionLocal
    from app.models.adr import ArchitectureDecision

    pid = _make_project(client)
    _seed_for_adrs(client, pid)
    db = SessionLocal()
    try:
        db.execute(delete(ArchitectureDecision).where(ArchitectureDecision.project_id == pid))
        for code in ("ADR-999", "ADR-1000"):
            db.add(
                ArchitectureDecision(
                    project_id=pid,
                    code=code,
                    title=f"边界 {code}",
                )
            )
        db.commit()

        resp = client.post(f"/api/v1/projects/{pid}/adrs/generate")
        assert resp.status_code == 201, f"expected 201, got {resp.status_code}: {resp.text}"
        codes = [a["code"] for a in resp.json()]
        assert all(_code_number(c) > 1000 for c in codes), f"expected >1000, got {codes}"
    finally:
        db.execute(delete(ArchitectureDecision).where(ArchitectureDecision.project_id == pid))
        db.commit()
        db.close()

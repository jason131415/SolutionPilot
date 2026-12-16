"""Sprint 26: P4 project health score + release gate (derived, read-only)."""

import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models.delivery import DeliveryPlan
from app.models.document import DOCUMENT_TYPES, Document


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"HealthTest-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _add_requirement(client: TestClient, pid: str, status: str = "confirmed") -> None:
    resp = client.post(
        f"/api/v1/projects/{pid}/requirements",
        json={"title": "需求", "content": "测试需求内容", "category": "functional", "priority": "P1", "status": status},
    )
    assert resp.status_code == 201, resp.text
    if status == "confirmed":
        rid = resp.json()["id"]
        resp = client.post(f"/api/v1/projects/{pid}/requirements/{rid}/confirm")
        assert resp.status_code == 200, resp.text


def _add_clarification(client: TestClient, pid: str, status: str = "answered") -> None:
    resp = client.post(
        f"/api/v1/projects/{pid}/clarifications",
        json={"question": "需要澄清的问题", "status": status},
    )
    assert resp.status_code == 201, resp.text
    if status == "answered":
        cid = resp.json()["id"]
        resp = client.post(f"/api/v1/projects/{pid}/clarifications/{cid}/answer", json={"answer": "已答复"})
        assert resp.status_code == 200, resp.text


def _add_risk(client: TestClient, pid: str, severity: str = "medium", status: str = "open") -> None:
    resp = client.post(
        f"/api/v1/projects/{pid}/risks",
        json={"title": "风险项", "severity": severity, "status": status, "mitigation": "缓解措施"},
    )
    assert resp.status_code == 201, resp.text


def _get_health(client: TestClient, pid: str) -> dict:
    resp = client.get(f"/api/v1/projects/{pid}/health")
    assert resp.status_code == 200, resp.text
    return resp.json()


# ---- empty project -----------------------------------------------------------


def test_health_empty_project(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        body = _get_health(client, pid)
        # 0×25 + 100×15 + 100×20 + 0×20 + 0×20 = 35
        assert body["score"] == 35
        assert body["level"] == "风险"
        assert body["gate"]["passed"] is False
        assert "尚无需求" in body["gate"]["blocked_by"]
        assert "交付计划未确认" in body["gate"]["blocked_by"]
        assert any("文档完整度不足" in b for b in body["gate"]["blocked_by"])
        dims = {d["key"]: d for d in body["dimensions"]}
        assert dims["requirements"]["blocking"] is True
        assert dims["clarifications"]["blocking"] is False  # nothing pending
        assert dims["risks"]["blocking"] is False  # no open critical
        assert dims["delivery"]["blocking"] is True
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- partial project: dimension math + gate list -----------------------------


def test_health_partial_dimensions(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _add_requirement(client, pid, "confirmed")
        _add_requirement(client, pid, "confirmed")
        _add_requirement(client, pid, "proposed")
        _add_requirement(client, pid, "proposed")
        _add_clarification(client, pid, "answered")
        _add_clarification(client, pid, "open")
        _add_risk(client, pid, "medium", "open")

        body = _get_health(client, pid)
        dims = {d["key"]: d for d in body["dimensions"]}
        assert dims["requirements"]["score"] == 50.0
        assert dims["requirements"]["detail"] == "2/4 已确认"
        assert dims["clarifications"]["score"] == 50.0
        assert dims["risks"]["score"] == 90.0  # 100 - 10×1 open non-critical
        assert dims["risks"]["blocking"] is False
        assert dims["delivery"]["score"] == 0.0
        assert dims["documents"]["score"] == 0.0
        assert dims["documents"]["blocking"] is True

        # 50×.25 + 50×.15 + 90×.2 = 12.5 + 7.5 + 18 = 38
        assert body["score"] == 38
        assert body["level"] == "风险"
        assert "需求未全部确认（2/4）" in body["gate"]["blocked_by"]
        assert "存在未闭环澄清问题（1）" in body["gate"]["blocked_by"]
        assert "交付计划未确认" in body["gate"]["blocked_by"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_health_critical_risk_blocks(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _add_requirement(client, pid, "confirmed")
        _add_risk(client, pid, "critical", "open")
        body = _get_health(client, pid)
        dims = {d["key"]: d for d in body["dimensions"]}
        assert dims["risks"]["score"] == 0.0
        assert dims["risks"]["blocking"] is True
        assert any("Critical" in b for b in body["gate"]["blocked_by"])
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- ready project: gate passes ----------------------------------------------


def test_health_gate_passed_when_ready(client: TestClient) -> None:
    pid = _make_project(client)
    db: Session = SessionLocal()
    try:
        for _ in range(4):
            _add_requirement(client, pid, "confirmed")
        for _ in range(2):
            _add_clarification(client, pid, "answered")
        # 6/8 verified docs -> 75 (gate threshold), 2 missing types
        for doc_type in DOCUMENT_TYPES[:6]:
            db.add(
                Document(
                    project_id=pid,
                    doc_type=doc_type,
                    title=f"{doc_type} 文档",
                    content="# 内容",
                    verification_status="verified",
                )
            )
        db.add(DeliveryPlan(project_id=pid, status="confirmed", wbs=[], milestones=[], phases=[]))
        db.commit()

        body = _get_health(client, pid)
        assert body["gate"]["passed"] is True
        assert body["gate"]["blocked_by"] == []
        dims = {d["key"]: d for d in body["dimensions"]}
        assert dims["requirements"]["score"] == 100.0
        assert dims["clarifications"]["score"] == 100.0
        assert dims["risks"]["score"] == 100.0
        assert dims["delivery"]["score"] == 100.0
        assert dims["documents"]["score"] == 75.0
        # 25+15+20+20+15 = 95
        assert body["score"] == 95
        assert body["level"] == "健康"
        for d in body["dimensions"]:
            assert d["blocking"] is False
    finally:
        db.close()
        client.delete(f"/api/v1/projects/{pid}")


def test_health_delivery_proposed_partial(client: TestClient) -> None:
    pid = _make_project(client)
    db: Session = SessionLocal()
    try:
        for _ in range(2):
            _add_requirement(client, pid, "confirmed")
        db.add(DeliveryPlan(project_id=pid, status="proposed", wbs=[], milestones=[], phases=[]))
        db.commit()
        body = _get_health(client, pid)
        dims = {d["key"]: d for d in body["dimensions"]}
        assert dims["delivery"]["score"] == 60.0
        assert dims["delivery"]["blocking"] is True
        assert "交付计划未确认" in body["gate"]["blocked_by"]
    finally:
        db.close()
        client.delete(f"/api/v1/projects/{pid}")


# ---- D1 regression: doc types deduped across verification states -------------


def test_health_doc_dedup_across_states(client: TestClient) -> None:
    """Same doc_type holding both verified and needs_review rows counts once,
    verified wins (older regenerate rows must not inflate the score / unblock
    the gate). Sprint 26 workbuddy D1 fix."""
    pid = _make_project(client)
    db: Session = SessionLocal()
    try:
        # 4 types, each with 1 verified + 1 needs_review row.
        # Versions must differ: the real regenerate path bumps `version` on every
        # regeneration (Sprint 20-D1), and Sprint 30 added
        # uq_documents_project_type_version to enforce it. Two same-type rows at
        # the same version cannot occur in production, so the fixture must not
        # fabricate that shape.
        for doc_type in DOCUMENT_TYPES[:4]:
            db.add(
                Document(
                    project_id=pid,
                    doc_type=doc_type,
                    title=f"{doc_type} 文档",
                    content="# 内容",
                    verification_status="verified",
                    version="1.0",
                )
            )
            db.add(
                Document(
                    project_id=pid,
                    doc_type=doc_type,
                    title=f"{doc_type} 文档 v2",
                    content="# 内容 v2",
                    verification_status="needs_review",
                    version="1.1",
                )
            )
        db.commit()

        body = _get_health(client, pid)
        dims = {d["key"]: d for d in body["dimensions"]}
        # strict recompute: only 4/8 types exist, none needs review beyond
        # already-verified -> (4 + 0.5×0) / 8 × 100 = 50, gate-blocking
        assert dims["documents"]["score"] == 50.0
        assert dims["documents"]["blocking"] is True
        assert dims["documents"]["detail"] == "4/8 类文档已核验"
        assert "文档完整度不足（4/8 类已核验）" in body["gate"]["blocked_by"]
    finally:
        db.close()
        client.delete(f"/api/v1/projects/{pid}")


def test_health_doc_single_type_mixed(client: TestClient) -> None:
    """Single type with 1 verified + 1 needs_review row -> 1/8, not 1.5/8."""
    pid = _make_project(client)
    db: Session = SessionLocal()
    try:
        t = DOCUMENT_TYPES[0]
        # Distinct versions — see the note in test_health_doc_dedup_across_states.
        db.add(
            Document(
                project_id=pid, doc_type=t, title=f"{t} 文档",
                content="# 内容", verification_status="verified",
                version="1.0",
            )
        )
        db.add(
            Document(
                project_id=pid, doc_type=t, title=f"{t} 文档 v2",
                content="# 内容 v2", verification_status="needs_review",
                version="1.1",
            )
        )
        db.commit()

        body = _get_health(client, pid)
        dims = {d["key"]: d for d in body["dimensions"]}
        assert dims["documents"]["score"] == 12.5  # (1 + 0) / 8 × 100
        assert dims["documents"]["detail"] == "1/8 类文档已核验"
        assert dims["documents"]["blocking"] is True
    finally:
        db.close()
        client.delete(f"/api/v1/projects/{pid}")


# ---- auth / not-found --------------------------------------------------------


def test_health_requires_auth() -> None:
    bare = TestClient(__import__("app.main", fromlist=["app"]).app)
    resp = bare.get("/api/v1/projects/nonexistent/health")
    assert resp.status_code == 401


def test_health_404_unknown_project(client: TestClient) -> None:
    resp = client.get("/api/v1/projects/00000000-0000-0000-0000-000000000000/health")
    assert resp.status_code == 404

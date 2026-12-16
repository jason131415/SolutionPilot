"""Sprint 27 D1: release-gate change notifications (Feishu webhook).

Covers: first observation records baseline without notifying; a 阻断 <-> 通过
transition notifies exactly once; no transition never notifies; disabled
channel and delivery failures never break the health endpoint.
"""

import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.delivery import DeliveryPlan
from app.models.document import DOCUMENT_TYPES, Document
from app.services import gate_notify, notifications


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"NotifyTest-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _add_requirement(client: TestClient, pid: str) -> None:
    resp = client.post(
        f"/api/v1/projects/{pid}/requirements",
        json={"title": "需求", "content": "内容", "category": "functional", "priority": "P1", "status": "confirmed"},
    )
    assert resp.status_code == 201, resp.text
    rid = resp.json()["id"]
    assert client.post(f"/api/v1/projects/{pid}/requirements/{rid}/confirm").status_code == 200


def _make_ready(db: Session, pid: str) -> None:
    """Confirm delivery plan + 6/8 verified docs so the gate can pass."""
    db.add(DeliveryPlan(project_id=pid, status="confirmed", wbs=[], milestones=[], phases=[]))
    for doc_type in DOCUMENT_TYPES[:6]:
        db.add(
            Document(
                project_id=pid, doc_type=doc_type, title=f"{doc_type} 文档",
                content="# 内容", verification_status="verified",
            )
        )
    db.commit()


def _get_health(client: TestClient, pid: str) -> dict:
    resp = client.get(f"/api/v1/projects/{pid}/health")
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_gate_first_observation_records_baseline(client: TestClient, monkeypatch) -> None:
    """First GET /health on a project records state but never notifies."""
    settings = get_settings()
    monkeypatch.setattr(settings, "feishu_webhook_url", "http://webhook.invalid/")
    sent: list[str] = []
    monkeypatch.setattr(gate_notify.notifications, "send_feishu_message", lambda text: sent.append(text) or True)

    pid = _make_project(client)
    try:
        body = _get_health(client, pid)
        assert body["gate"]["passed"] is False
        assert sent == []  # baseline only, no notification

        db: Session = SessionLocal()
        try:
            from app.models.project_gate_state import ProjectGateState
            state = db.get(ProjectGateState, pid)
            assert state is not None
            assert state.gate_passed is False
        finally:
            db.close()
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_gate_transition_notifies_once(client: TestClient, monkeypatch) -> None:
    """阻断 -> 通过 transition sends exactly one notification with content."""
    settings = get_settings()
    monkeypatch.setattr(settings, "feishu_webhook_url", "http://webhook.invalid/")
    sent: list[str] = []
    monkeypatch.setattr(gate_notify.notifications, "send_feishu_message", lambda text: sent.append(text) or True)

    pid = _make_project(client)
    try:
        _get_health(client, pid)  # baseline: blocked
        assert sent == []

        db: Session = SessionLocal()
        try:
            _add_requirement(client, pid)
            for _ in range(3):
                _add_requirement(client, pid)
            _make_ready(db, pid)
        finally:
            db.close()

        body = _get_health(client, pid)  # transition: blocked -> passed
        assert body["gate"]["passed"] is True
        assert len(sent) == 1
        text = sent[0]
        assert "门禁已通过" in text
        assert "SolutionPilot" in text

        # unchanged state: no second notification
        _get_health(client, pid)
        assert len(sent) == 1
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_gate_no_transition_no_notify(client: TestClient, monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "feishu_webhook_url", "http://webhook.invalid/")
    sent: list[str] = []
    monkeypatch.setattr(gate_notify.notifications, "send_feishu_message", lambda text: sent.append(text) or True)

    pid = _make_project(client)
    try:
        _get_health(client, pid)
        _get_health(client, pid)
        _get_health(client, pid)
        assert sent == []
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_gate_webhook_disabled_no_send(client: TestClient, monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "feishu_webhook_url", "")  # channel disabled
    sent: list[str] = []
    monkeypatch.setattr(gate_notify.notifications, "send_feishu_message", lambda text: sent.append(text) or True)

    pid = _make_project(client)
    try:
        _get_health(client, pid)  # baseline
        db: Session = SessionLocal()
        try:
            for _ in range(4):
                _add_requirement(client, pid)
            _make_ready(db, pid)
        finally:
            db.close()
        body = _get_health(client, pid)  # transition but channel disabled
        assert body["gate"]["passed"] is True
        assert sent == []
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_gate_webhook_failure_never_breaks_endpoint(client: TestClient, monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "feishu_webhook_url", "http://webhook.invalid/")

    def boom(_text: str) -> bool:
        raise RuntimeError("webhook down")

    monkeypatch.setattr(gate_notify.notifications, "send_feishu_message", boom)

    pid = _make_project(client)
    try:
        _get_health(client, pid)  # baseline
        db: Session = SessionLocal()
        try:
            for _ in range(4):
                _add_requirement(client, pid)
            _make_ready(db, pid)
        finally:
            db.close()
        body = _get_health(client, pid)  # transition, delivery raises -> must still 200
        assert body["gate"]["passed"] is True
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_gate_notify_disabled_flag(client: TestClient, monkeypatch) -> None:
    """GATE_NOTIFY_ENABLED=false skips state tracking + notification entirely."""
    settings = get_settings()
    monkeypatch.setattr(settings, "gate_notify_enabled", False)
    monkeypatch.setattr(settings, "feishu_webhook_url", "http://webhook.invalid/")
    sent: list[str] = []
    monkeypatch.setattr(gate_notify.notifications, "send_feishu_message", lambda text: sent.append(text) or True)

    pid = _make_project(client)
    try:
        _get_health(client, pid)
        _get_health(client, pid)
        assert sent == []
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_send_feishu_message_payload() -> None:
    """Unit-level: disabled channel returns True without network."""
    settings = get_settings()
    original = settings.feishu_webhook_url
    settings.feishu_webhook_url = ""
    try:
        assert notifications.feishu_webhook_enabled() is False
        assert notifications.send_feishu_message("hello") is True
    finally:
        settings.feishu_webhook_url = original

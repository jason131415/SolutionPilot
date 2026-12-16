"""Sprint 28 A5: streaming requirement agent (SSE).

Covers: rule-engine fallback stream; LLM streaming with delta fan-out and
persisted result; client-cancel records `aborted` and persists nothing; LLM
failure emits an error event and records `failed` (never silent).
"""
import json
import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.ai.llm_client import LLMClient, LLMError, LLMStreamCancelled, ChatResult
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.agent_run import AgentRun


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"StreamTest-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _add_input(client: TestClient, pid: str, content: str) -> None:
    client.post(
        f"/api/v1/projects/{pid}/inputs",
        json={"title": "source", "content": content, "source": "customer"},
    )


SAMPLE = "客户需要企业级 AI 知识助手，支持文档检索与问答，数据不出域。"


def _parse_sse(body: str) -> list[dict]:
    """Parse `event:`/`data:` frames into a list of events."""
    events: list[dict] = []
    current: dict = {}
    for line in body.splitlines():
        if line.startswith("event: "):
            current["type"] = line[len("event: "):]
        elif line.startswith("data: "):
            current["data"] = json.loads(line[len("data: "):])
            if current.get("type"):
                events.append(current)
                current = {}
    return events


def _fake_stream_factory(deltas: list[str], usage=None):
    """Return a chat_stream class replacement yielding deltas + a ChatResult."""

    def _fake(self, messages, temperature=0.2, max_tokens=2048, is_cancelled=None):
        for d in deltas:
            yield d
        yield ChatResult(
            content="".join(deltas), model="mock-model",
            prompt_tokens=10, completion_tokens=20, latency_ms=5,
        )

    return _fake


def test_stream_fallback_when_llm_not_configured(client: TestClient, monkeypatch) -> None:
    """No LLM_API_KEY -> SSE stream carries stage/fallback/result events and the
    rule-engine output, exactly like the blocking path."""
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_api_key", "")

    pid = _make_project(client)
    try:
        _add_input(client, pid, SAMPLE)
        with client.stream(
            "POST", f"/api/v1/projects/{pid}/agents/requirement/run/stream"
        ) as resp:
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")
            body = "".join(resp.iter_text())
        events = _parse_sse(body)

        types = [e["type"] for e in events]
        assert "stage" in types and "result" in types
        stages = [e["data"]["stage"] for e in events if e["type"] == "stage"]
        assert "context" in stages and "fallback" in stages

        result = next(e["data"] for e in events if e["type"] == "result")
        assert result["status"] == "fallback"
        assert result["created"]  # rule engine produced requirements

        # audit recorded as fallback
        db: Session = SessionLocal()
        try:
            run = db.query(AgentRun).filter(AgentRun.project_id == pid).first()
            assert run is not None and run.status == "fallback"
        finally:
            db.close()
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_stream_llm_delta_and_persist(client: TestClient, monkeypatch) -> None:
    """LLM configured + streaming -> delta events fan out and requirements are
    persisted on the result event."""
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_api_key", "test-key")

    payload = {
        "requirements": [
            {"title": "流式测试需求 A", "category": "functional", "priority": "P1",
             "description": "d", "confidence": 0.9},
            {"title": "知识库安全合规审计要求", "category": "security", "priority": "P0",
             "description": "d2", "confidence": 0.8},
        ]
    }
    text = json.dumps(payload, ensure_ascii=False)
    cut = len(text) // 2
    monkeypatch.setattr(LLMClient, "chat_stream", _fake_stream_factory([text[:cut], text[cut:]]))

    # The semantic-dedupe judge runs a second (non-streaming) call after the
    # main extraction. Without this mock it would leak a real HTTP request
    # (invalid local key -> 401) and fall back to the similarity check, which
    # used to drop one of the two look-alike fixture titles.
    def _fake_chat_json(self, messages, max_tokens=2048, temperature=0.2, **kw):
        system = messages[0]["content"] if messages else ""
        if "语义去重" in system:
            return ChatResult(content="", model="mock-model", prompt_tokens=1,
                              completion_tokens=1), {"keep": [0, 1]}
        raise AssertionError("unexpected non-streaming LLM call outside dedupe")

    monkeypatch.setattr(LLMClient, "chat_json", _fake_chat_json)

    pid = _make_project(client)
    try:
        _add_input(client, pid, SAMPLE)
        with client.stream(
            "POST", f"/api/v1/projects/{pid}/agents/requirement/run/stream"
        ) as resp:
            assert resp.status_code == 200
            body = "".join(resp.iter_text())
        events = _parse_sse(body)

        types = [e["type"] for e in events]
        assert "delta" in types
        deltas = "".join(e["data"]["delta"] for e in events if e["type"] == "delta")
        assert deltas == text  # full LLM output streamed out

        stages = [e["data"]["stage"] for e in events if e["type"] == "stage"]
        assert "llm" in stages and "persist" in stages

        result = next(e["data"] for e in events if e["type"] == "result")
        assert result["status"] == "success"
        assert len(result["created"]) == 2

        # persisted + audit success
        reqs = client.get(f"/api/v1/projects/{pid}/requirements").json()
        titles = [r["title"] for r in reqs]
        assert "流式测试需求 A" in titles and "知识库安全合规审计要求" in titles
        db: Session = SessionLocal()
        try:
            run = db.query(AgentRun).filter(AgentRun.project_id == pid).first()
            assert run is not None and run.status == "success"
        finally:
            db.close()
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_stream_cancelled_records_aborted_and_persists_nothing(
    client: TestClient, monkeypatch
) -> None:
    """Client disconnect (is_cancelled=True) -> AgentRun `aborted`, zero
    requirements written, output cleared (D4)."""
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    payload = {"requirements": [{"title": "不应落库的需求", "category": "functional",
                                 "priority": "P1", "confidence": 0.7}]}
    text = json.dumps(payload, ensure_ascii=False)
    monkeypatch.setattr(LLMClient, "chat_stream", _fake_stream_factory([text]))

    from app.agents.requirement_agent import run_requirement_agent_streamed

    pid = _make_project(client)
    try:
        _add_input(client, pid, SAMPLE)
        emitted: list[dict] = []
        db: Session = SessionLocal()
        try:
            run_requirement_agent_streamed(
                db, pid, emitted.append, is_cancelled=lambda: True
            )
            result = next(e for e in emitted if e["type"] == "result")
            assert result["status"] == "aborted"
            assert result["created"] == []
            run = db.query(AgentRun).filter(AgentRun.project_id == pid).first()
            assert run is not None and run.status == "aborted"
            assert run.output == ""  # D4: cancelled output not kept as "generated"
        finally:
            db.close()
        reqs = client.get(f"/api/v1/projects/{pid}/requirements").json()
        assert reqs == []
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_stream_midway_cancel_raises_cancelled_and_aborts(
    client: TestClient, monkeypatch
) -> None:
    """A5 fix D1: when the LLM stream reader itself detects the cancel flag it
    raises LLMStreamCancelled mid-stream -> the run is `aborted`, zero
    requirements persisted, and nothing is recorded as failed/502."""
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_api_key", "test-key")

    def _cancel_midstream(self, messages, temperature=0.2, max_tokens=2048,
                          is_cancelled=None):
        # Emulates the real chat_stream: polls is_cancelled between deltas.
        for i, d in enumerate(['{"req', 'uirements": []}']):
            if is_cancelled is not None and is_cancelled():
                raise LLMStreamCancelled("stream cancelled by client")
            yield d
        if is_cancelled is not None and is_cancelled():
            raise LLMStreamCancelled("stream cancelled by client")
        yield ChatResult(content="", model="mock-model", prompt_tokens=0,
                         completion_tokens=0, latency_ms=0)

    monkeypatch.setattr(LLMClient, "chat_stream", _cancel_midstream)

    from app.agents.requirement_agent import run_requirement_agent_streamed

    pid = _make_project(client)
    try:
        _add_input(client, pid, SAMPLE)
        emitted: list[dict] = []
        db: Session = SessionLocal()
        try:
            run_requirement_agent_streamed(
                db, pid, emitted.append, is_cancelled=lambda: True
            )
            types = [e["type"] for e in emitted]
            assert "error" not in types, f"unexpected error event: {emitted}"
            result = next(e for e in emitted if e["type"] == "result")
            assert result["status"] == "aborted"
            assert result["created"] == []
            run = db.query(AgentRun).filter(AgentRun.project_id == pid).first()
            assert run is not None and run.status == "aborted"
            assert run.output == ""
        finally:
            db.close()
        assert client.get(f"/api/v1/projects/{pid}/requirements").json() == []
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_stream_llm_failure_emits_error_and_records_failed(
    client: TestClient, monkeypatch
) -> None:
    """LLM stream raises -> SSE error event; AgentRun recorded `failed`.

    Sprint 47 (P1-12): the SSE error event must carry the *sanitized* 502
    wording — the raw vendor text ("mock llm down") stays in the AgentRun
    audit row, never crosses the SSE boundary.
    """
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_api_key", "test-key")

    def _boom(self, messages, temperature=0.2, max_tokens=2048, is_cancelled=None):
        raise LLMError("mock llm down")
        yield  # pragma: no cover — makes it a generator

    monkeypatch.setattr(LLMClient, "chat_stream", _boom)

    pid = _make_project(client)
    try:
        _add_input(client, pid, SAMPLE)
        with client.stream(
            "POST", f"/api/v1/projects/{pid}/agents/requirement/run/stream"
        ) as resp:
            assert resp.status_code == 200
            body = "".join(resp.iter_text())
        events = _parse_sse(body)
        errs = [e for e in events if e["type"] == "error"]
        assert errs, f"expected an error event, got {[e['type'] for e in events]}"
        message = errs[0]["data"]["message"]
        assert "mock llm down" not in message, "vendor error text leaked into SSE"
        assert "Agent requirement failed" in message
        db: Session = SessionLocal()
        try:
            run = db.query(AgentRun).filter(AgentRun.project_id == pid).first()
            assert run is not None and run.status == "failed"
            assert "mock llm down" in (run.output or ""), "audit must keep the full error"
        finally:
            db.close()
    finally:
        client.delete(f"/api/v1/projects/{pid}")

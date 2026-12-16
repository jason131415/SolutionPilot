"""Physical boundary tests use fake handle_request, never a socket/Provider."""
from concurrent.futures import ThreadPoolExecutor
import multiprocessing
import sqlite3

import httpx
import pytest

from app.ai.llm_client import LLMClient, LLMError
from app.ai.request_budget import BudgetDenied, RequestBudget, initialize_ledger
from app.ai.wire_audit import wire_capture
from app.core.config import get_settings


def _worker(args):
    path, limit = args
    try:
        RequestBudget(path, "auth", limit).reserve(httpx.Request("POST", "https://fake.invalid", json={}))
        return True
    except BudgetDenied:
        return False


def _used(path):
    with sqlite3.connect(path) as db:
        return db.execute("SELECT used FROM budget").fetchone()[0]


@pytest.fixture
def setup_budget(tmp_path, monkeypatch):
    path = tmp_path / "budget.sqlite3"
    def setup(limit=2):
        initialize_ledger(str(path), "auth", limit)
        settings = get_settings()
        for name, value in dict(llm_retest_mode=True, llm_retest_authorization="auth",
                                llm_retest_request_limit=limit, llm_retest_ledger=str(path),
                                llm_api_key="offline-dummy", llm_api_base="https://fake.invalid",
                                llm_retry_backoff_seconds=0).items():
            monkeypatch.setattr(settings, name, value)
        return path
    return setup


@pytest.fixture
def fake_send(monkeypatch):
    calls = []
    def send(self, request):
        calls.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"},
                                                     "finish_reason": "stop"}]})
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    return calls


def test_twentieth_allowed_twenty_first_never_enters_transport(setup_budget, fake_send):
    path = setup_budget(20)
    for _ in range(19):
        LLMClient().chat([])
    assert _used(path) == len(fake_send) == 19
    LLMClient().chat([])
    assert _used(path) == len(fake_send) == 20
    with pytest.raises(LLMError, match="exhausted") as exc:
        LLMClient().chat([])
    assert not exc.value.retryable
    assert _used(path) == len(fake_send) == 20
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT COUNT(*) FROM events WHERE outcome='denied'").fetchone()[0] == 1


@pytest.mark.parametrize("purpose", ["initial", "continuation", "retry", "schema_repair", "identity_probe"])
def test_every_purpose_and_new_run_scenario_share_authorization(setup_budget, fake_send, purpose):
    path = setup_budget(1)
    with wire_capture(purpose="identity_probe", project_id="scenario1", task="run1"):
        LLMClient().chat([])
    with wire_capture(purpose=purpose, project_id="scenario2", task="new_run"):
        with pytest.raises(LLMError, match="exhausted"):
            LLMClient().chat_json([])
    assert _used(path) == len(fake_send) == 1


@pytest.mark.parametrize("failure", ["status", "connect"])
def test_sent_failure_consumes_budget_and_is_not_refunded(setup_budget, monkeypatch, failure):
    path = setup_budget(1)
    calls = []
    def send(self, request):
        calls.append(request)
        if failure == "connect":
            raise httpx.ConnectError("offline", request=request)
        return httpx.Response(503, text="fake unavailable")
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    for _ in range(2):
        with pytest.raises(LLMError):
            LLMClient().chat([])
    assert _used(path) == len(calls) == 1


def test_stream_uses_same_budget(setup_budget, fake_send):
    path = setup_budget(1)
    LLMClient().chat([])
    with pytest.raises(LLMError, match="exhausted"):
        list(LLMClient().chat_stream([]))
    assert _used(path) == len(fake_send) == 1


@pytest.mark.parametrize("kind", ["missing", "corrupt", "directory", "authorization", "limit", "config"])
def test_unavailable_or_invalid_ledger_is_fail_closed(setup_budget, fake_send, kind):
    path = setup_budget(1)
    if kind == "missing":
        path.unlink()
    elif kind == "corrupt":
        path.write_text("not sqlite")
    elif kind == "directory":
        path.unlink()
        path.mkdir()
    elif kind == "authorization":
        get_settings().llm_retest_authorization = "different"
    elif kind == "limit":
        get_settings().llm_retest_request_limit = 2
    else:
        get_settings().llm_retest_ledger = ""
    with pytest.raises(LLMError):
        LLMClient().chat([])
    assert fake_send == []


def test_threads_cannot_overspend(setup_budget, fake_send):
    path = setup_budget(2)
    def call(_):
        try:
            LLMClient().chat([])
            return True
        except LLMError:
            return False
    with ThreadPoolExecutor(max_workers=12) as pool:
        assert sum(pool.map(call, range(24))) == 2
    assert _used(path) == len(fake_send) == 2


def test_processes_and_restart_share_persistent_budget(setup_budget):
    path = setup_budget(2)
    ctx = multiprocessing.get_context("spawn")
    with ctx.Pool(4) as pool:
        assert sum(pool.map(_worker, [(str(path), 2)] * 12)) == 2
    with ctx.Pool(1) as pool:
        assert pool.map(_worker, [(str(path), 2)]) == [False]
    assert _used(path) == 2


def test_reinitialize_cannot_reset_ledger(setup_budget):
    path = setup_budget(1)
    assert _worker((str(path), 1))
    with pytest.raises(FileExistsError):
        initialize_ledger(str(path), "auth", 1)
    assert _used(path) == 1


def test_sdk_transport_auto_retry_disabled(setup_budget, monkeypatch, fake_send):
    setup_budget(1)
    original = httpx.HTTPTransport.__init__
    options = []
    def init(self, *args, **kwargs):
        options.append(kwargs)
        original(self, *args, **kwargs)
    monkeypatch.setattr(httpx.HTTPTransport, "__init__", init)
    LLMClient().chat([])
    assert options == [{"retries": 0, "http2": False, "trust_env": False}]
    assert len(fake_send) == 1


def test_normal_mode_does_not_read_ledger(setup_budget, fake_send):
    path = setup_budget(1)
    get_settings().llm_retest_mode = False
    get_settings().llm_retest_ledger = ""
    for _ in range(3):
        LLMClient().chat([])
    assert _used(path) == 0
    assert len(fake_send) == 3


@pytest.mark.parametrize("limit", [0, 21])
def test_invalid_authorized_ceiling_refused(tmp_path, limit):
    with pytest.raises(BudgetDenied):
        initialize_ledger(str(tmp_path / "budget"), "auth", limit)

@pytest.mark.parametrize("kind", ["continuation", "retry", "schema_repair"])
def test_real_agent_control_flow_cannot_bypass_gate(setup_budget, monkeypatch, kind):
    from app.agents.base_agent import BaseAgent
    from pydantic import BaseModel
    from fastapi import HTTPException
    path = setup_budget(1)
    calls = []
    def send(self, request):
        calls.append(request)
        if kind == "retry":
            return httpx.Response(503, text="offline retry")
        return httpx.Response(200, json={"choices": [{
            "message": {"content": '{"x":' if kind == "continuation" else '{}'},
            "finish_reason": "length" if kind == "continuation" else "stop",
        }]})
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    agent = BaseAgent(llm=LLMClient())
    if kind == "schema_repair":
        class RequiredOutput(BaseModel):
            required: str
        agent.output_schema = RequiredOutput
        # Avoid DB writes here; run_llm still executes the actual validation
        # and repair control flow, including the second transport attempt.
        monkeypatch.setattr(agent, "_record", lambda *a, **kw: type("Run", (), {"id": "fake-run"})())
        monkeypatch.setattr(agent, "_persist_wire_audit", lambda *a, **kw: None)
        with pytest.raises(HTTPException):
            agent.run_llm(None, "fake-project", "repair", "context", system_prompt="offline")
    else:
        with pytest.raises(LLMError, match="exhausted"):
            agent._call_with_retry([])
    assert _used(path) == len(calls) == 1
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT COUNT(*) FROM events WHERE outcome='denied'").fetchone()[0] == 1


def test_native_connection_retries_never_hide_additional_attempts(setup_budget, monkeypatch):
    import httpcore
    path = setup_budget(1)
    attempts = []
    def connect(*args, **kwargs):
        attempts.append(1)
        raise httpcore.ConnectError("fake connect failure; no socket")
    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", connect)
    with pytest.raises(LLMError):
        LLMClient().chat([])
    assert attempts == [1]
    assert _used(path) == 1


def test_blocked_attempt_is_not_saved_as_sent_wire(setup_budget, fake_send):
    setup_budget(1)
    with wire_capture() as cap:
        LLMClient().chat([])
        with pytest.raises(LLMError):
            LLMClient().chat([])
    assert len(cap.records) == len(fake_send) == 1


def test_disabling_wire_audit_does_not_disable_budget(setup_budget, fake_send, monkeypatch):
    path = setup_budget(1)
    monkeypatch.setattr(get_settings(), "wire_audit_enabled", False)
    LLMClient().chat([])
    with pytest.raises(LLMError):
        LLMClient().chat([])
    assert _used(path) == len(fake_send) == 1


def test_admitted_stream_consumes_budget_before_next_session(setup_budget, monkeypatch):
    path = setup_budget(1)
    calls = []
    def send(self, request):
        calls.append(request)
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n')
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    pieces = list(LLMClient().chat_stream([]))
    assert pieces[0] == "ok"
    with pytest.raises(LLMError, match="exhausted"):
        LLMClient().chat([])
    assert _used(path) == len(calls) == 1

"""B2-02 (RC4 Exit Review P1-01): requested / actual model observability.

Covers the TEST-MODEL-01..11 matrix:
  01 BaseAgent success            requested=deepseek-chat / actual=deepseek-flash
  02 DocumentAgent success        same semantics as BaseAgent
  03 transport failure            requested set, actual=null, legacy model=requested
  04 fallback                     model="", requested=null, actual=null
  05 provider returned no model   requested set, actual=null (never write requested)
  06 retry / continuation         per-call A→B preserved; AgentRun.actual=B
  07 schema repair                actual from last observed provider response
  08 stream success               requested / actual correct
  09 API list/detail              3 fields present and correct
  10 historical legacy row        requested/actual stay null via API (no inference)
  11 usage analytics              requested_models / actual_models / mismatch
Plus: stream abort (section 15) records requested=model, actual=null.
"""
from __future__ import annotations

import uuid
import json

import pytest
from fastapi import HTTPException
from pydantic import BaseModel

from app.agents.base_agent import BaseAgent, _CallBudget, _last_observed_actual_model
from app.agents.document_agent import DocumentAgent
from app.ai.llm_client import ChatResult, LLMError, LLMStreamCancelled
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.agent_run import AgentRun


def _make_project(client) -> str:
    resp = client.post(
        "/api/v1/projects",
        json={"name": f"ModelObs-{uuid.uuid4().hex[:8]}"},
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _result(content: str, *, actual: str | None, requested: str = "deepseek-chat",
            model: str | None = None, finish: str = "stop",
            prompt: int = 10, completion: int = 5, latency: int = 3) -> ChatResult:
    """ChatResult with explicit requested/actual semantics (B2-02)."""
    return ChatResult(
        content=content,
        model=model or (actual or requested),
        requested_model=requested,
        actual_model=actual,
        prompt_tokens=prompt,
        completion_tokens=completion,
        latency_ms=latency,
        finish_reason=finish,
    )


class _StubLLM:
    """Scripted LLM double: records calls, replays per-call outcomes.

    Outcomes are consumed in order (the last entry repeats once exhausted).
    `chat_json_outcomes` entries are (ChatResult, data) tuples or exceptions;
    `chat_outcomes` entries are ChatResult objects or exceptions;
    `stream_outcome` is a list of pieces (str deltas / final ChatResult).
    """

    def __init__(self, model: str = "deepseek-chat", configured: bool = True) -> None:
        self.model = model
        self._configured = configured
        self.chat_json_outcomes: list[object] = []
        self.chat_outcomes: list[object] = []
        self.stream_outcome: list[object] = []
        self.chat_json_calls = 0
        self.chat_calls = 0
        self.stream_calls = 0

    @property
    def configured(self) -> bool:
        return self._configured

    def chat_json(self, messages, temperature=0.2, max_tokens=2048):
        self.chat_json_calls += 1
        outcome = self.chat_json_outcomes[min(self.chat_json_calls - 1, len(self.chat_json_outcomes) - 1)]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def chat(self, messages, temperature=0.2, max_tokens=2048):
        self.chat_calls += 1
        outcome = self.chat_outcomes[min(self.chat_calls - 1, len(self.chat_outcomes) - 1)]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def chat_stream(self, messages, temperature=0.2, max_tokens=2048, is_cancelled=None):
        self.stream_calls += 1
        for piece in self.stream_outcome:
            yield piece

    def parse_json_reply(self, content: str):
        from app.ai.llm_client import LLMClient
        # delegate to the real parser so fenced/truncated JSON behaves identically
        return LLMClient().parse_json_reply(content)


class _OkSchema(BaseModel):
    ok: int


class _ProbeAgent(BaseAgent):
    name = "probe"
    prompt_version = "probe/v1"
    output_schema = _OkSchema
    max_retries = 0


def _run(agent: BaseAgent, pid: str, task: str = "task", context: str = "ctx",
         stream: bool = False, is_cancelled=None):
    db = SessionLocal()
    try:
        return agent.run_llm(
            db, pid, task, context, system_prompt="SYS",
            stream=stream, is_cancelled=is_cancelled,
        )
    finally:
        db.close()


# ---------------------------------------------------------------------------
# TEST-MODEL-01: BaseAgent success — requested / actual split
# ---------------------------------------------------------------------------


def test_model_01_base_agent_success_requested_actual(client) -> None:
    pid = _make_project(client)
    try:
        llm = _StubLLM()
        llm.chat_json_outcomes = [
            (_result('{"ok": 1}', actual="deepseek-flash"), {"ok": 1}),
        ]
        agent = _ProbeAgent(llm=llm)  # type: ignore[arg-type]
        status, data, run = _run(agent, pid)
        assert status == "success"
        assert data == {"ok": 1}
        assert run.model == "deepseek-chat"
        assert run.requested_model == "deepseek-chat"
        assert run.actual_model == "deepseek-flash"

        # API returns all three fields on list and detail (TEST-MODEL-09).
        listed = client.get(f"/api/v1/projects/{pid}/agent-runs").json()
        assert len(listed) == 1
        row = listed[0]
        assert row["model"] == "deepseek-chat"
        assert row["requested_model"] == "deepseek-chat"
        assert row["actual_model"] == "deepseek-flash"
        detail = client.get(f"/api/v1/projects/{pid}/agent-runs/{run.id}").json()
        assert detail["model"] == "deepseek-chat"
        assert detail["requested_model"] == "deepseek-chat"
        assert detail["actual_model"] == "deepseek-flash"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---------------------------------------------------------------------------
# TEST-MODEL-02: DocumentAgent success — identical semantics to BaseAgent
# ---------------------------------------------------------------------------


def test_model_02_document_agent_success_same_semantics(client) -> None:
    pid = _make_project(client)
    try:
        llm = _StubLLM()
        llm.chat_outcomes = [
            _result("# 文档\n正文内容", actual="deepseek-flash"),
        ]
        agent = DocumentAgent(llm=llm)  # type: ignore[arg-type]
        db = SessionLocal()
        try:
            status, content, run = agent.run_document(db, pid, "task", "ctx")
        finally:
            db.close()
        assert status == "success"
        assert content.startswith("# 文档")
        assert run.model == "deepseek-chat"
        assert run.requested_model == "deepseek-chat"
        assert run.actual_model == "deepseek-flash"
        detail = client.get(f"/api/v1/projects/{pid}/agent-runs/{run.id}").json()
        assert detail["model"] == "deepseek-chat"
        assert detail["requested_model"] == "deepseek-chat"
        assert detail["actual_model"] == "deepseek-flash"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---------------------------------------------------------------------------
# TEST-MODEL-03: transport failure before any provider response
# ---------------------------------------------------------------------------


def test_model_03_transport_failure_requested_set_actual_null(client) -> None:
    pid = _make_project(client)
    try:
        llm = _StubLLM()
        llm.chat_json_outcomes = [LLMError("transport boom", retryable=False)]
        agent = _ProbeAgent(llm=llm)  # type: ignore[arg-type]
        with pytest.raises(HTTPException) as excinfo:
            _run(agent, pid)
        assert excinfo.value.status_code == 502
        runs = client.get(f"/api/v1/projects/{pid}/agent-runs").json()
        assert len(runs) == 1
        row = runs[0]
        assert row["status"] == "failed"
        assert row["model"] == "deepseek-chat"
        assert row["requested_model"] == "deepseek-chat"
        assert row["actual_model"] is None
        # failed output keeps the per-call trace readable
        assert "[provider-calls]" in row["output"]
        trace = __import__("json").loads(row["output"].split("[provider-calls]", 1)[1].strip())
        assert trace[0]["purpose"] == "initial"
        assert trace[0]["outcome"] == "error"
        assert trace[0]["requested_model"] == "deepseek-chat"
        assert trace[0]["actual_model"] is None
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---------------------------------------------------------------------------
# TEST-MODEL-04: fallback — no provider request means no model facts
# ---------------------------------------------------------------------------


def test_model_04_fallback_no_model_facts(client) -> None:
    pid = _make_project(client)
    try:
        llm = _StubLLM(configured=False)
        agent = _ProbeAgent(llm=llm)  # type: ignore[arg-type]
        status, data, run = _run(agent, pid)
        assert status == "fallback"
        assert run.model == ""
        assert run.requested_model is None
        assert run.actual_model is None
        row = client.get(f"/api/v1/projects/{pid}/agent-runs").json()[0]
        assert row["model"] == ""
        assert row["requested_model"] is None
        assert row["actual_model"] is None
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---------------------------------------------------------------------------
# TEST-MODEL-05: provider returned NO model field — actual stays null
# ---------------------------------------------------------------------------


def test_model_05_provider_no_model_field_actual_null(client) -> None:
    pid = _make_project(client)
    try:
        llm = _StubLLM()
        # ChatResult.model falls back to the requested model (legacy client
        # behavior), but actual_model is None: the provider returned no model.
        llm.chat_json_outcomes = [
            (_result('{"ok": 1}', actual=None, model="deepseek-chat"), {"ok": 1}),
        ]
        agent = _ProbeAgent(llm=llm)  # type: ignore[arg-type]
        status, _, run = _run(agent, pid)
        assert status == "success"
        assert run.model == "deepseek-chat"  # legacy mirrors requested
        assert run.requested_model == "deepseek-chat"
        assert run.actual_model is None  # never silently written as requested
        row = client.get(f"/api/v1/projects/{pid}/agent-runs").json()[0]
        assert row["actual_model"] is None
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---------------------------------------------------------------------------
# TEST-MODEL-06: continuation — per-call A→B preserved, run actual = B
# ---------------------------------------------------------------------------


def test_model_06_continuation_preserves_per_call_models(client) -> None:
    # Direct per-call trace check: initial returns A, continuation returns B.
    llm = _StubLLM()
    llm.chat_json_outcomes = [
        (_result('{"ok":', actual="provider-model-A", finish="length"), None),
    ]
    llm.chat_outcomes = [
        _result(' 1}', actual="provider-model-B"),
    ]
    agent = _ProbeAgent(llm=llm)  # type: ignore[arg-type]
    trace = []
    budget = _CallBudget(get_settings().llm_max_calls_per_operation)
    data, _, _ = agent._call_json_with_continuation(
        [{"role": "user", "content": "x"}], 2048, budget, trace=trace
    )
    assert data == {"ok": 1}
    assert [r.actual_model for r in trace] == ["provider-model-A", "provider-model-B"]
    assert [r.requested_model for r in trace] == ["deepseek-chat", "deepseek-chat"]

    # Run-level: AgentRun.actual_model = last observed provider model (B).
    pid = _make_project(client)
    try:
        llm2 = _StubLLM()
        llm2.chat_json_outcomes = [
            (_result('{"ok":', actual="provider-model-A", finish="length"), None),
        ]
        llm2.chat_outcomes = [_result(' 1}', actual="provider-model-B")]
        agent2 = _ProbeAgent(llm=llm2)  # type: ignore[arg-type]
        status, _, run = _run(agent2, pid)
        assert status == "success"
        assert run.requested_model == "deepseek-chat"
        assert run.actual_model == "provider-model-B"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---------------------------------------------------------------------------
# TEST-MODEL-07: schema repair — actual from last observed provider response
# ---------------------------------------------------------------------------


def test_model_07_schema_repair_actual_from_last_observed(client) -> None:
    pid = _make_project(client)
    try:
        llm = _StubLLM()
        llm.chat_json_outcomes = [
            (_result('{"bad": 1}', actual="provider-model-A"), {"bad": 1}),
            (_result('{"ok": 1}', actual="provider-model-B"), {"ok": 1}),
        ]
        agent = _ProbeAgent(llm=llm)  # type: ignore[arg-type]
        agent.max_retries = 1  # allow the repair pass
        status, data, run = _run(agent, pid)
        assert status == "success"
        assert data == {"ok": 1}
        assert llm.chat_json_calls == 2  # initial + schema_repair
        assert run.requested_model == "deepseek-chat"
        assert run.actual_model == "provider-model-B"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


@pytest.mark.parametrize("stop_reason", ["call_limit", "attempt_limit"])
def test_schema_failure_keeps_exact_parsed_response_without_a_denied_repair(client, monkeypatch, stop_reason):
    """Schema errors survive single-call mode and the ordinary display slice."""
    pid = _make_project(client)
    monkeypatch.setattr(get_settings(), "llm_max_calls_per_operation", 1 if stop_reason == "call_limit" else 3)
    monkeypatch.setattr(get_settings(), "agent_run_output_audit_chars", 64)
    bad = {"missing_required_field": "保留失败响应字段。" * 3000 + "RAW-END"}
    llm = _StubLLM()
    llm.chat_json_outcomes = [(_result(json.dumps(bad), actual="provider-model-A", prompt=17, completion=9), bad)]
    agent = _ProbeAgent(llm=llm)  # type: ignore[arg-type]
    agent.max_retries = 2 if stop_reason == "call_limit" else 0
    try:
        with pytest.raises(HTTPException) as excinfo:
            _run(agent, pid)
        assert excinfo.value.status_code == 502
        assert "schema validation" in excinfo.value.detail
        assert "RAW-END" not in excinfo.value.detail
        assert llm.chat_json_calls == 1
        with SessionLocal() as db:
            run = db.query(AgentRun).filter_by(project_id=pid).one()
            assert run.status == "failed" and run.actual_model == "provider-model-A"
            assert (run.tokens_in, run.tokens_out) == (17, 9)
            assert len(run.output) > 64 and "budget exhausted" not in run.output
            parsed = json.loads(run.output.split("[schema-failure]\n", 1)[1].split("\n[provider-calls]", 1)[0])
            assert parsed["failure_kind"] == "schema_validation"
            assert parsed["parsed_output"] == bad
            assert parsed["errors"][0]["loc"] == ["ok"]
            assert parsed["repair_sent"] is False and parsed["calls_used"] == 1
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_model_07b_repair_exhausted_keeps_last_observed_actual(client) -> None:
    """Section 14 case B: later repair fails — actual = last observed (A)."""
    pid = _make_project(client)
    try:
        llm = _StubLLM()
        llm.chat_json_outcomes = [
            (_result('{"bad": 1}', actual="provider-model-A"), {"bad": 1}),
            LLMError("transport boom", retryable=False),
        ]
        agent = _ProbeAgent(llm=llm)  # type: ignore[arg-type]
        agent.max_retries = 1
        with pytest.raises(HTTPException) as excinfo:
            _run(agent, pid)
        assert excinfo.value.status_code == 502
        row = client.get(f"/api/v1/projects/{pid}/agent-runs").json()[0]
        assert row["status"] == "failed"
        assert row["requested_model"] == "deepseek-chat"
        assert row["actual_model"] == "provider-model-A"
        # per-call trace keeps call 1 (A) and the failed call 2 (error, no actual)
        trace = __import__("json").loads(row["output"].split("[provider-calls]", 1)[1].strip())
        assert trace[0]["actual_model"] == "provider-model-A"
        assert trace[1]["actual_model"] is None
        assert trace[1]["outcome"] == "error"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---------------------------------------------------------------------------
# TEST-MODEL-08: streaming success — requested / actual correct
# ---------------------------------------------------------------------------


def test_model_08_stream_success_requested_actual(client) -> None:
    pid = _make_project(client)
    try:
        llm = _StubLLM()
        llm.stream_outcome = [
            '{"ok":',
            " 1}",
            _result('{"ok": 1}', actual="deepseek-flash"),
        ]
        agent = _ProbeAgent(llm=llm)  # type: ignore[arg-type]
        status, data, run = _run(agent, pid, stream=True)
        assert status == "success"
        assert data == {"ok": 1}
        assert llm.stream_calls == 1
        assert run.model == "deepseek-chat"
        assert run.requested_model == "deepseek-chat"
        assert run.actual_model == "deepseek-flash"
        row = client.get(f"/api/v1/projects/{pid}/agent-runs").json()[0]
        assert row["requested_model"] == "deepseek-chat"
        assert row["actual_model"] == "deepseek-flash"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---------------------------------------------------------------------------
# Section 15: stream abort — requested recorded, actual stays null (no guessing)
# ---------------------------------------------------------------------------


def test_model_stream_abort_records_requested_actual_null(client, monkeypatch) -> None:
    from app.ai.llm_client import LLMClient
    from app.agents.requirement_agent import run_requirement_agent_streamed

    settings = get_settings()
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    monkeypatch.setattr(settings, "llm_model", "deepseek-chat")

    def _cancel_midstream(self, messages, temperature=0.2, max_tokens=2048, is_cancelled=None):
        for d in ['{"req', 'uirements": []}']:
            if is_cancelled is not None and is_cancelled():
                raise LLMStreamCancelled("stream cancelled by client")
            yield d
        if is_cancelled is not None and is_cancelled():
            raise LLMStreamCancelled("stream cancelled by client")
        yield ChatResult(content="", model="mock-model", prompt_tokens=0,
                         completion_tokens=0, latency_ms=0)

    monkeypatch.setattr(LLMClient, "chat_stream", _cancel_midstream)

    pid = _make_project(client)
    try:
        client.post(
            f"/api/v1/projects/{pid}/inputs",
            json={"title": "source", "content": "客户需要库存管理系统", "source": "customer"},
        )
        emitted: list[dict] = []
        db = SessionLocal()
        try:
            run_requirement_agent_streamed(db, pid, emitted.append, is_cancelled=lambda: True)
            result = next(e for e in emitted if e["type"] == "result")
            assert result["status"] == "aborted"
            run = db.query(AgentRun).filter(AgentRun.project_id == pid).first()
            assert run is not None and run.status == "aborted"
            assert run.model == "deepseek-chat"
            assert run.requested_model == "deepseek-chat"
            assert run.actual_model is None
        finally:
            db.close()
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---------------------------------------------------------------------------
# TEST-MODEL-10: historical legacy row — nulls preserved, API never infers
# ---------------------------------------------------------------------------


def test_model_10_historical_row_no_inference(client) -> None:
    pid = _make_project(client)
    try:
        db = SessionLocal()
        try:
            run = AgentRun(
                project_id=pid, agent_name="requirement", task="t",
                model="deepseek-chat", prompt_version="requirement/v1",
                tokens_in=1, tokens_out=1, latency_ms=1.0, status="success",
            )
            db.add(run)
            db.commit()
            run_id = run.id
        finally:
            db.close()

        for row in (
            client.get(f"/api/v1/projects/{pid}/agent-runs").json()[0],
            client.get(f"/api/v1/projects/{pid}/agent-runs/{run_id}").json(),
        ):
            assert row["model"] == "deepseek-chat"
            assert row["requested_model"] is None
            assert row["actual_model"] is None
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---------------------------------------------------------------------------
# TEST-MODEL-11: usage analytics — requested / actual / mismatch
# ---------------------------------------------------------------------------


def test_model_11_usage_analytics_requested_actual_mismatch(client) -> None:
    pid = _make_project(client)
    try:
        db = SessionLocal()
        try:
            def _add(agent: str, model: str = "deepseek-chat",
                     requested: str | None = None, actual: str | None = None) -> None:
                db.add(AgentRun(
                    project_id=pid, agent_name=agent, task=f"task-{agent}",
                    model=model, requested_model=requested, actual_model=actual,
                    prompt_version=f"{agent}/v1",
                    tokens_in=1, tokens_out=1, latency_ms=1.0, status="success",
                ))

            _add("requirement", requested="deepseek-chat", actual="deepseek-flash")  # mismatch
            _add("solution", requested="deepseek-chat", actual="deepseek-chat")     # match
            _add("review", requested="deepseek-chat", actual=None)                  # provider gave no model
            _add("document", model="deepseek-chat", requested=None, actual=None)    # historical legacy row
            db.commit()
        finally:
            db.close()

        d = client.get(f"/api/v1/projects/{pid}/agents/usage").json()
        # requested_models: only new-semantics rows with a requested model
        assert d["requested_models"] == {"deepseek-chat": 3}
        # actual_models: only rows where the provider actually returned a model
        assert d["actual_models"] == {"deepseek-flash": 1, "deepseek-chat": 1}
        # mismatch: only rows with BOTH columns non-null and different
        assert d["model_mismatch_runs"] == 1
        # legacy models field keeps counting all rows by legacy `model`
        assert d["models"] == {"deepseek-chat": 4}
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---------------------------------------------------------------------------
# Helper-level: _last_observed_actual_model
# ---------------------------------------------------------------------------


def test_last_observed_actual_model_helper() -> None:
    from app.agents.base_agent import ProviderCallRecord

    assert _last_observed_actual_model([]) is None
    assert _last_observed_actual_model([
        ProviderCallRecord(index=1, purpose="initial", outcome="ok", actual_model=None),
    ]) is None
    assert _last_observed_actual_model([
        ProviderCallRecord(index=1, purpose="initial", outcome="ok", actual_model="A"),
        ProviderCallRecord(index=2, purpose="continuation", outcome="error", actual_model=None),
        ProviderCallRecord(index=3, purpose="continuation", outcome="ok", actual_model="B"),
    ]) == "B"
    # provider-to_dict includes the model fields
    rec = ProviderCallRecord(index=1, purpose="initial", outcome="ok",
                             requested_model="deepseek-chat", actual_model="deepseek-flash")
    d = rec.to_dict()
    assert d["requested_model"] == "deepseek-chat"
    assert d["actual_model"] == "deepseek-flash"

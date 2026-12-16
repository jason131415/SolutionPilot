"""Sprint 34 — the two bounds an agent run must respect.

1. `_CallBudget`: one logical operation may spend at most `max_llm_calls`
   calls. Before this, the two retry layers multiplied — `run_llm` retried the
   validate/repair cycle 3× and each of those called `_call_with_retry`, which
   retried 3× itself, for a worst case of 9 full-price calls. The worst-case
   test below reproduces exactly that path (two transport failures then a
   success, per outer attempt, with the schema never validating).
2. `_fit_prompt`: what goes on the wire is bounded by a token budget. Only the
   *audit record* was ever truncated; the prompt itself was unbounded.
"""
from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.agents.base_agent import BaseAgent, estimate_tokens
from app.ai.llm_client import ChatResult, LLMError
from app.core.config import get_settings
from app.core.database import SessionLocal


class _Out(BaseModel):
    """Schema the fake LLM will always fail to satisfy."""

    needed: str


class _FakeLLM:
    """Counts calls and replays a scripted outcome per call.

    `outcomes` is consumed in order; the last entry repeats once exhausted.
    Each entry is either an exception instance (raise) or a dict (return).
    """

    model = "mock-model"

    def __init__(self, outcomes: list[object], configured: bool = True) -> None:
        self.outcomes = outcomes
        self.calls = 0
        self.seen_messages: list[list[dict]] = []
        self._configured = configured

    @property
    def configured(self) -> bool:
        return self._configured

    def chat_json(self, messages, temperature=0.2, max_tokens=2048):
        self.seen_messages.append(messages)
        outcome = self.outcomes[min(self.calls, len(self.outcomes) - 1)]
        self.calls += 1
        if isinstance(outcome, Exception):
            raise outcome
        return (
            ChatResult(
                content="{}", model=self.model,
                prompt_tokens=11, completion_tokens=7, latency_ms=3,
            ),
            outcome,
        )


class _Agent(BaseAgent):
    name = "budget-test"
    prompt_version = "base/v1"
    output_schema = _Out


def _make_project(client) -> str:
    return client.post(
        "/api/v1/projects", json={"name": f"Budget-{uuid.uuid4().hex[:8]}"}
    ).json()["id"]


def _run(agent: _Agent, db: Session, pid: str, context: str = "hello"):
    return agent.run_llm(db, pid, "task", context, system_prompt="SYS")


# ---- 1. call budget ----------------------------------------------------------


def test_successful_run_spends_one_call(client) -> None:
    pid = _make_project(client)
    db = SessionLocal()
    try:
        agent = _Agent(llm=_FakeLLM([{"needed": "ok"}]))  # type: ignore[arg-type]
        status, data, _ = _run(agent, db, pid)
        assert status == "success"
        assert data == {"needed": "ok"}
        assert agent.llm.calls == 1
    finally:
        db.close()
        client.delete(f"/api/v1/projects/{pid}")


def test_worst_case_spends_three_calls_not_nine(client) -> None:
    """Sprint 34's headline fix, reproducing the 3×3 path.

    Per outer attempt the transport fails twice and then succeeds, while the
    payload never satisfies the schema — so every outer attempt *wants* three
    calls. Three outer attempts would be nine. The shared budget stops it at
    three and the run fails loudly instead of quietly spending the rest.
    """
    pid = _make_project(client)
    db = SessionLocal()
    try:
        outcomes: list[object] = []
        for _ in range(3):  # per outer attempt: fail, fail, succeed-but-invalid
            outcomes += [LLMError("transport blip"), LLMError("transport blip"), {"wrong": 1}]
        agent = _Agent(llm=_FakeLLM(outcomes))  # type: ignore[arg-type]

        with pytest.raises(HTTPException) as excinfo:
            _run(agent, db, pid)

        assert excinfo.value.status_code == 502
        limit = get_settings().llm_max_calls_per_operation
        assert agent.llm.calls == limit, (
            f"{agent.llm.calls} LLM calls for one operation (limit {limit}) — "
            "the retry layers are multiplying again"
        )
        assert agent.llm.calls < 9, "the old 3x3 worst case is back"
    finally:
        db.close()
        client.delete(f"/api/v1/projects/{pid}")


def test_budget_exhaustion_records_the_spend(client) -> None:
    """A failed run must state how many calls it burned."""
    pid = _make_project(client)
    db = SessionLocal()
    try:
        agent = _Agent(llm=_FakeLLM([{"wrong": 1}]))  # type: ignore[arg-type]
        with pytest.raises(HTTPException):
            _run(agent, db, pid)

        from app.models.agent_run import AgentRun

        run = (
            db.query(AgentRun)
            .filter(AgentRun.project_id == pid)
            .order_by(AgentRun.created_at.desc())
            .first()
        )
        assert run is not None and run.status == "failed"
        assert "LLM calls" in (run.output or ""), run.output
    finally:
        db.close()
        client.delete(f"/api/v1/projects/{pid}")


# ---- 2. prompt budget --------------------------------------------------------


def test_large_context_is_trimmed_before_it_is_sent(client) -> None:
    pid = _make_project(client)
    db = SessionLocal()
    try:
        agent = _Agent(llm=_FakeLLM([{"needed": "ok"}]))  # type: ignore[arg-type]
        huge = "客户需求描述。" * 200_000  # ~1.4M chars of CJK, far past the budget
        _run(agent, db, pid, context=huge)

        sent = agent.llm.seen_messages[0][1]["content"]
        assert len(sent) < len(huge), "the oversized context went out untrimmed"
        assert "已截断" in sent, "the model must be told the input is partial"
        budget = get_settings().llm_max_prompt_tokens
        assert estimate_tokens(sent) <= budget
    finally:
        db.close()
        client.delete(f"/api/v1/projects/{pid}")


def test_small_context_is_sent_verbatim(client) -> None:
    """Truncation must not fire on ordinary inputs — no marker, no loss."""
    pid = _make_project(client)
    db = SessionLocal()
    try:
        agent = _Agent(llm=_FakeLLM([{"needed": "ok"}]))  # type: ignore[arg-type]
        small = "客户希望建立企业级 AI 知识助手，5000 员工。"
        _run(agent, db, pid, context=small)

        sent = agent.llm.seen_messages[0][1]["content"]
        assert sent == small
        assert "已截断" not in sent
    finally:
        db.close()
        client.delete(f"/api/v1/projects/{pid}")


def test_repair_attempt_uses_the_same_trimmed_context(client) -> None:
    """A schema-failed first call must not leak the untrimmed context on repair.

    The first attempt sends `_fit_prompt`-trimmed input (asserted by
    test_large_context_is_trimmed_before_it_is_sent). Before this fix the repair
    pass rebuilt messages with the RAW `input_context`, so an oversized project
    went out untrimmed — and over budget — on every repair attempt, undoing the
    Sprint 34 prompt-budget bound. The repair user message must be byte-identical
    to the first attempt's, and must itself respect the budget.
    """
    pid = _make_project(client)
    db = SessionLocal()
    try:
        # First call returns something that fails the schema -> repair; the
        # second call succeeds. Both messages are recorded by the fake LLM.
        agent = _Agent(llm=_FakeLLM([{"wrong": 1}, {"needed": "ok"}]))  # type: ignore[arg-type]
        huge = "客户需求描述。" * 200_000  # ~1.4M chars of CJK, far past the budget
        status, data, _ = _run(agent, db, pid, context=huge)

        assert status == "success"
        assert data == {"needed": "ok"}
        first, repair = agent.llm.seen_messages[0], agent.llm.seen_messages[1]
        # Repair user message (index 1) must match the first attempt's, and the
        # whole repair message list must contain exactly one user context slot.
        assert repair[1]["role"] == "user"
        assert repair[1]["content"] == first[1]["content"], (
            "repair re-sent the raw input_context instead of the trimmed one"
        )
        assert "已截断" in repair[1]["content"]
        budget = get_settings().llm_max_prompt_tokens
        assert estimate_tokens(repair[1]["content"]) <= budget
    finally:
        db.close()
        client.delete(f"/api/v1/projects/{pid}")


def test_repair_attempt_is_untrimmed_context_guarded_by_small_inputs(client) -> None:
    """Regression guard: on ordinary inputs the repair pass must keep sending
    the input verbatim (no marker), exactly like the first attempt."""
    pid = _make_project(client)
    db = SessionLocal()
    try:
        agent = _Agent(llm=_FakeLLM([{"wrong": 1}, {"needed": "ok"}]))  # type: ignore[arg-type]
        small = "客户希望建立企业级 AI 知识助手，5000 员工。"
        status, data, _ = _run(agent, db, pid, context=small)

        assert status == "success"
        assert data == {"needed": "ok"}
        first, repair = agent.llm.seen_messages[0], agent.llm.seen_messages[1]
        assert repair[1]["content"] == small
        assert repair[1]["content"] == first[1]["content"]
        assert "已截断" not in repair[1]["content"]
    finally:
        db.close()
        client.delete(f"/api/v1/projects/{pid}")


def test_estimate_tokens_is_conservative_for_cjk() -> None:
    """The estimator must never under-count, or the budget leaks."""
    assert estimate_tokens("中文八字") == 4          # 1 token per CJK char
    assert estimate_tokens("a" * 400) == 100          # 4 ASCII chars per token
    assert estimate_tokens("") == 0
    mixed = "hello 世界" * 10
    assert estimate_tokens(mixed) >= len(mixed) // 4

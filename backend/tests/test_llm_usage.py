"""LLM usage analytics tests (spec §12.1)."""
import uuid

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.models.agent_run import AgentRun


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects",
        json={"name": "Usage P", "customer": "C", "industry": "M", "phase": "Discovery"},
    )
    return resp.json()["id"]


def _add_run(pid: str, agent: str, status: str, tin: int, tout: int, latency: float,
             model: str = "deepseek-chat") -> None:
    db = SessionLocal()
    try:
        db.add(AgentRun(
            project_id=pid, agent_name=agent, task=f"task-{agent}",
            model=model, prompt_version=f"{agent}/v1",
            tokens_in=tin, tokens_out=tout, latency_ms=latency, status=status,
        ))
        db.commit()
    finally:
        db.close()


def test_usage_empty_project(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.get(f"/api/v1/projects/{pid}/agents/usage")
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["total_runs"] == 0
        assert data["success_rate"] == 0.0
        assert data["total_tokens"] == 0
        assert data["by_agent"] == []
        assert data["daily"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_usage_aggregation_and_per_agent(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _add_run(pid, "requirement", "success", 100, 50, 5000.0)
        _add_run(pid, "requirement", "success", 200, 80, 3000.0)
        _add_run(pid, "review", "failed", 0, 0, 0.0, model="")
        _add_run(pid, "document", "fallback", 0, 0, 0.0, model="")

        resp = client.get(f"/api/v1/projects/{pid}/agents/usage")
        assert resp.status_code == 200, resp.text
        d = resp.json()
        assert d["total_runs"] == 4
        assert d["success"] == 2 and d["failed"] == 1 and d["fallback"] == 1
        assert d["success_rate"] == 50.0
        assert d["tokens_in"] == 300 and d["tokens_out"] == 130
        assert d["total_tokens"] == 430
        # avg latency ignores zero-latency rows
        assert d["avg_latency_ms"] == 4000.0
        # per-agent, sorted by tokens desc: requirement first
        req = next(a for a in d["by_agent"] if a["agent_name"] == "requirement")
        assert req["runs"] == 2 and req["tokens"] == 430
        assert req["avg_latency_ms"] == 4000.0
        assert d["by_agent"][0]["agent_name"] == "requirement"
        # model distribution: rule-engine for empty model
        assert d["models"].get("deepseek-chat") == 2
        assert d["models"].get("rule-engine") == 2
        # daily series covers today with 4 runs
        today = d["daily"][-1]
        assert today["runs"] == 4 and today["tokens"] == 430
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_global_usage_endpoint(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _add_run(pid, "solution", "success", 10, 20, 1000.0)
        resp = client.get("/api/v1/analytics/llm-usage?days=7")
        assert resp.status_code == 200, resp.text
        d = resp.json()
        assert d["window_days"] == 7
        assert d["total_runs"] >= 1
        assert any(a["agent_name"] == "solution" for a in d["by_agent"])
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_project_usage_not_found_404(client: TestClient) -> None:
    assert client.get(f"/api/v1/projects/{uuid.uuid4()}/agents/usage").status_code == 404


def test_usage_days_bounds(client: TestClient) -> None:
    assert client.get("/api/v1/analytics/llm-usage?days=0").status_code == 422
    assert client.get("/api/v1/analytics/llm-usage?days=9999").status_code == 422


# ---- Sprint 34: cost model ---------------------------------------------------


def test_cost_is_unavailable_without_configured_prices(client: TestClient) -> None:
    """No prices => an explicit refusal, never a zero that reads as free."""
    pid = _make_project(client)
    try:
        _add_run(pid, "requirement", "success", 1_000_000, 500_000, 1000.0)
        d = client.get(f"/api/v1/projects/{pid}/agents/usage").json()

        assert d["cost"]["available"] is False
        assert "未配置价格" in d["cost"]["reason"]
        # the per-agent block refuses the same way
        assert d["by_agent"][0]["cost"]["available"] is False
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_cost_is_computed_when_prices_are_configured(client: TestClient, monkeypatch) -> None:
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "llm_price_input_per_mtok", 2.0)
    monkeypatch.setattr(settings, "llm_price_output_per_mtok", 8.0)
    monkeypatch.setattr(settings, "llm_price_currency", "CNY")

    pid = _make_project(client)
    try:
        # 1M in @ 2.0 + 0.5M out @ 8.0 = 2.0 + 4.0
        _add_run(pid, "requirement", "success", 1_000_000, 500_000, 1000.0)
        d = client.get(f"/api/v1/projects/{pid}/agents/usage").json()

        cost = d["cost"]
        assert cost["available"] is True
        assert cost["currency"] == "CNY"
        assert cost["input"] == 2.0
        assert cost["output"] == 4.0
        assert cost["total"] == 6.0
        assert d["by_agent"][0]["cost"]["total"] == 6.0
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_usage_never_loads_the_audit_payload(client: TestClient) -> None:
    """Sprint 34 — the §5.8 anti-pattern, asserted as gone.

    The aggregation used to `select(AgentRun)` (every column) and sum in Python.
    On the dev database 156 rows carried 1.29 MB of `output` + `input_context`
    text that no part of the aggregation reads. This asserts the statements
    touching `agent_runs` never pull those columns.
    """
    from sqlalchemy import event

    from app.core.database import engine

    pid = _make_project(client)
    statements: list[str] = []

    def _record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    try:
        # a payload large enough that fetching it would be visible
        db = SessionLocal()
        try:
            db.add(AgentRun(
                project_id=pid, agent_name="requirement", task="t",
                model="deepseek-chat", prompt_version="requirement/v1",
                tokens_in=10, tokens_out=20, latency_ms=100.0, status="success",
                output="x" * 20000, input_context="y" * 10000,
            ))
            db.commit()
        finally:
            db.close()

        event.listen(engine, "before_cursor_execute", _record)
        try:
            resp = client.get(f"/api/v1/projects/{pid}/agents/usage")
        finally:
            event.remove(engine, "before_cursor_execute", _record)

        assert resp.status_code == 200
        agent_run_sql = [s for s in statements if "agent_runs" in s]
        assert agent_run_sql, "expected the endpoint to query agent_runs"
        offenders = [s for s in agent_run_sql if "output" in s or "input_context" in s]
        assert offenders == [], (
            "the usage aggregation is fetching the audit payload again:\n"
            + "\n".join(s[:200] for s in offenders)
        )
    finally:
        client.delete(f"/api/v1/projects/{pid}")

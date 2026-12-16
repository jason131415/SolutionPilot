"""LLM usage analytics over the AgentRun audit trail (spec §12.1 cost/observability).

Sprint 34 rewrote the aggregation. It used to `select(AgentRun)` — every column
of every row — and then `sum()`/`len()`/group in Python, which is §5.8's exact
anti-pattern. Measured on the dev database: 156 rows carried **1.29 MB** of
`output` + `input_context` text, none of which the aggregation reads, and the
query cost grows with the audit trail (rows are 20 KB-capped) rather than with
the number of numbers being computed.

Everything now aggregates in SQL, and only the columns being aggregated are
selected.

Cost is reported only when prices are configured. Both rates default to 0, in
which case `cost.available` is False and the reason is stated — an invented
price would be worse than no price (§5.7).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import TypedDict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.agent_run import AgentRun

AGENT_LABELS = {
    "requirement": "需求分析",
    "clarification": "澄清问题",
    "risks": "风险识别",
    "solution": "方案蓝图",
    "ai_design": "AI Design",
    "review": "方案评审",
    "poc": "PoC 设计",
    "delivery": "交付计划",
    "document": "文档生成",
}



class _DailyRow(TypedDict):
    date: str
    runs: int
    tokens: int

def _cost_block(tokens_in: int, tokens_out: int) -> dict:
    """Estimated spend for the given token counts, or an explicit refusal.

    Rates come from settings so a price change is a config edit, not a code
    change. With no rates configured this reports `available: False` and why —
    never a zero that reads as "free".
    """
    settings = get_settings()
    price_in = settings.llm_price_input_per_mtok
    price_out = settings.llm_price_output_per_mtok
    if price_in <= 0 and price_out <= 0:
        return {
            "available": False,
            "reason": (
                "未配置价格：设置 LLM_PRICE_INPUT_PER_MTOK / "
                "LLM_PRICE_OUTPUT_PER_MTOK 后才有成本估算"
            ),
        }
    cost_in = tokens_in / 1_000_000 * price_in
    cost_out = tokens_out / 1_000_000 * price_out
    return {
        "available": True,
        "currency": settings.llm_price_currency,
        "input": round(cost_in, 6),
        "output": round(cost_out, 6),
        "total": round(cost_in + cost_out, 6),
        "price_input_per_mtok": price_in,
        "price_output_per_mtok": price_out,
    }


def _status_counts():
    """count(*) FILTER (WHERE status = ...) — one pass instead of four scans."""
    return (
        func.count().label("runs"),
        func.count().filter(AgentRun.status == "success").label("success"),
        func.count().filter(AgentRun.status == "fallback").label("fallback"),
        func.count().filter(AgentRun.status == "failed").label("failed"),
        func.coalesce(func.sum(AgentRun.tokens_in), 0).label("tokens_in"),
        func.coalesce(func.sum(AgentRun.tokens_out), 0).label("tokens_out"),
        # nullif(...,0) makes the "no latency recorded" rows drop out of the
        # average, matching the previous Python-side `if latency_ms > 0` filter.
        func.avg(func.nullif(AgentRun.latency_ms, 0)).label("avg_latency"),
    )


def usage_summary(
    db: Session,
    project_id: str | None = None,
    project_ids: set[str] | None = None,
    days: int = 30,
) -> dict:
    """Aggregate AgentRun rows into totals, per-agent breakdown and daily series.

    Scope: a single project (project_id), an explicit project set
    (project_ids, Sprint 22 visibility filter), or all projects when both are
    None.
    """
    days = min(max(days, 1), 365)
    since = datetime.now(timezone.utc) - timedelta(days=days)

    filters = [AgentRun.created_at >= since]
    if project_id:
        filters.append(AgentRun.project_id == project_id)
    elif project_ids is not None:
        filters.append(
            AgentRun.project_id.in_(project_ids)
            if project_ids
            else AgentRun.project_id.is_(None)
        )

    totals = db.execute(select(*_status_counts()).where(*filters)).one()
    total = int(totals.runs)
    tokens_in = int(totals.tokens_in)
    tokens_out = int(totals.tokens_out)

    by_agent = []
    for row in db.execute(
        select(AgentRun.agent_name, *_status_counts()).where(*filters).group_by(AgentRun.agent_name)
    ).all():
        row_in, row_out = int(row.tokens_in), int(row.tokens_out)
        by_agent.append(
            {
                "agent_name": row.agent_name,
                "label": AGENT_LABELS.get(row.agent_name, row.agent_name),
                "runs": int(row.runs),
                "success": int(row.success),
                "fallback": int(row.fallback),
                "failed": int(row.failed),
                "tokens_in": row_in,
                "tokens_out": row_out,
                "tokens": row_in + row_out,
                "avg_latency_ms": round(float(row.avg_latency or 0.0), 1),
                "cost": _cost_block(row_in, row_out),
            }
        )
    by_agent.sort(key=lambda x: x["tokens"], reverse=True)

    # Daily series, zero-filled across the window. Truncated in UTC explicitly:
    # the column is timestamptz and date_trunc would otherwise use the session
    # timezone, silently shifting buckets relative to the previous Python-side
    # grouping (which used the UTC value).
    day = func.date_trunc("day", func.timezone("UTC", AgentRun.created_at)).label("day")
    daily_map = {
        row.day.strftime("%Y-%m-%d"): (int(row.runs), int(row.tokens))
        for row in db.execute(
            select(
                day,
                func.count().label("runs"),
                func.coalesce(
                    func.sum(AgentRun.tokens_in + AgentRun.tokens_out), 0
                ).label("tokens"),
            )
            .where(*filters)
            .group_by(day)
        ).all()
        if row.day is not None
    }
    daily: list[_DailyRow] = []
    now = datetime.now(timezone.utc)
    for i in range(days):
        key = (now - timedelta(days=days - 1 - i)).strftime("%Y-%m-%d")
        runs, tokens = daily_map.get(key, (0, 0))
        daily.append({"date": key, "runs": runs, "tokens": tokens})
    # trim leading zeros for a compact chart, but always keep the last 7 days
    if len(daily) > 7:
        first_active = next((i for i, d in enumerate(daily) if d["runs"] > 0), len(daily) - 7)
        daily = daily[first_active:]

    # B2-02 (P1-01): `models` is the LEGACY field distribution over
    # AgentRun.model. Historical rows mixed requested and actual semantics and
    # are NOT trustworthy as "models actually used" — do not rename it to
    # actual. New consumers must use `requested_models` / `actual_models`.
    models = {
        (row.model or "rule-engine"): int(row.n)
        for row in db.execute(
            select(AgentRun.model, func.count().label("n")).where(*filters).group_by(AgentRun.model)
        ).all()
    }

    # B2-02: audit-grade model attribution over the new columns. Historical
    # rows (requested_model/actual_model NULL) never enter these buckets — no
    # guessing from legacy `model`.
    requested_models = {
        row.requested_model: int(row.n)
        for row in db.execute(
            select(AgentRun.requested_model, func.count().label("n"))
            .where(*filters, AgentRun.requested_model.isnot(None))
            .group_by(AgentRun.requested_model)
        ).all()
    }
    actual_models = {
        row.actual_model: int(row.n)
        for row in db.execute(
            select(AgentRun.actual_model, func.count().label("n"))
            .where(*filters, AgentRun.actual_model.isnot(None))
            .group_by(AgentRun.actual_model)
        ).all()
    }
    # Runs where the provider returned a model different from what was
    # requested. Both columns must be non-NULL (new-semantics rows only);
    # historical rows are excluded because their semantics are unknowable.
    model_mismatch_runs = int(
        db.execute(
            select(func.count())
            .where(
                *filters,
                AgentRun.requested_model.isnot(None),
                AgentRun.actual_model.isnot(None),
                AgentRun.requested_model != AgentRun.actual_model,
            )
        ).scalar()
        or 0
    )

    return {
        "window_days": days,
        "total_runs": total,
        "success": int(totals.success),
        "fallback": int(totals.fallback),
        "failed": int(totals.failed),
        "success_rate": round(int(totals.success) / total * 100, 1) if total else 0.0,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "total_tokens": tokens_in + tokens_out,
        "avg_latency_ms": round(float(totals.avg_latency or 0.0), 1),
        "cost": _cost_block(tokens_in, tokens_out),
        "models": models,
        "requested_models": requested_models,
        "actual_models": actual_models,
        "model_mismatch_runs": model_mismatch_runs,
        "by_agent": by_agent,
        "daily": daily,
    }

from pydantic import BaseModel


class UsageCost(BaseModel):
    """Estimated spend, or an explicit statement that it cannot be estimated.

    Sprint 34: `available=False` carries the reason, so a caller can never
    mistake "no prices configured" for "this was free".
    """

    available: bool
    reason: str | None = None
    currency: str | None = None
    input: float | None = None
    output: float | None = None
    total: float | None = None
    price_input_per_mtok: float | None = None
    price_output_per_mtok: float | None = None


class AgentUsage(BaseModel):
    agent_name: str
    label: str
    runs: int
    success: int
    fallback: int
    failed: int
    tokens_in: int
    tokens_out: int
    tokens: int
    avg_latency_ms: float
    cost: UsageCost


class DailyUsage(BaseModel):
    date: str
    runs: int
    tokens: int


class LLMUsageRead(BaseModel):
    window_days: int
    total_runs: int
    success: int
    fallback: int
    failed: int
    success_rate: float
    tokens_in: int
    tokens_out: int
    total_tokens: int
    avg_latency_ms: float
    cost: UsageCost
    # B2-02 (P1-01): `models` is the LEGACY distribution over AgentRun.model
    # (mixed semantics historically) — keep for backward compatibility, do not
    # read it as "models actually used". New audit-grade fields:
    models: dict[str, int]
    requested_models: dict[str, int]
    actual_models: dict[str, int]
    model_mismatch_runs: int
    by_agent: list[AgentUsage]
    daily: list[DailyUsage]

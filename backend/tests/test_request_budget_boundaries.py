"""Settlement boundaries: no network, unknown usage retains its reservation."""
from datetime import datetime, timedelta, timezone
import json
import sqlite3

import httpx
import pytest

from app.ai.request_budget import BudgetDenied, RequestBudget, initialize_ledger


@pytest.fixture
def monitor(tmp_path):
    path = tmp_path / "budget.sqlite3"
    policy = dict(mode="observed_usage_monitor", risk_accepted=True, currency="CNY",
                  stop_nano_cny=700_000_000, input_cny_per_mtok=2, output_cny_per_mtok=8,
                  requested_model="test", expected_actual_model="test",
                  endpoint="https://fake.invalid", price_source="offline",
                  price_verified_at=datetime.now(timezone.utc).isoformat(),
                  expires_at=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat())
    initialize_ledger(str(path), "offline", 2, policy)
    budget = RequestBudget(str(path), "offline", 2)
    # Exercise usage settlement AFTER a valid monitored reservation. The
    # transport contract requires an explicit bounded output request.
    reservation = budget.reserve(httpx.Request("POST", "https://fake.invalid",
                                               json={"model": "test", "max_tokens": 32}))
    return path, budget, reservation


@pytest.mark.parametrize("usage", [
    None, {},
    {"prompt_tokens": None, "completion_tokens": 1, "total_tokens": 1},
    {"prompt_tokens": True, "completion_tokens": 1, "total_tokens": 2},
    {"prompt_tokens": 1, "completion_tokens": 1.0, "total_tokens": 2},
    {"prompt_tokens": -1, "completion_tokens": 2, "total_tokens": 1},
    {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 3},
    {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2,
     "prompt_cache_hit_tokens": None, "prompt_cache_miss_tokens": 1},
    {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2,
     "prompt_cache_hit_tokens": True, "prompt_cache_miss_tokens": 0},
    {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2,
     "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 0},
    {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2,
     "completion_tokens_details": {"reasoning_tokens": 2}},
])
def test_invalid_tokens_remain_unknown_and_stop(monitor, usage):
    path, budget, reservation = monitor
    response = httpx.Response(200, json={"model": "test", "usage": usage})
    with pytest.raises(BudgetDenied, match="stopped"):
        budget.settle(reservation, response)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT used FROM budget").fetchone() == (1,)
        raw, cost = db.execute("SELECT usage,cost_nano_cny FROM settlements").fetchone()
        assert json.loads(raw) == usage
        assert cost is None
        total, inflight, halted = db.execute("SELECT total_nano_cny,inflight,halted FROM fee_monitor").fetchone()
        assert total == 0 and inflight is None and halted
    with pytest.raises(BudgetDenied, match="stopped"):
        budget.reserve(httpx.Request("POST", "https://fake.invalid", json={"model": "test"}))


def test_none_response_without_failure_is_unknown(monitor):
    path, budget, reservation = monitor
    with pytest.raises(BudgetDenied, match="stopped"):
        budget.settle(reservation, None)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT cost_nano_cny,http_status,error FROM settlements").fetchone() == (
            None, None, "unreliable or missing Provider usage/response")


@pytest.mark.parametrize("p,c", [(1, 0), (0, 1), (1, 1)])
def test_valid_zero_side_and_cache_boundaries_keep_conservative_price(monitor, p, c):
    path, budget, reservation = monitor
    budget.settle(reservation, httpx.Response(200, json={"model": "test",
        "choices": [{"index": 0, "message": {"content": "{}"}, "finish_reason": "stop"}], "usage": {
        "prompt_tokens": p, "completion_tokens": c, "total_tokens": p + c,
        "prompt_cache_hit_tokens": p, "prompt_cache_miss_tokens": 0,
        "completion_tokens_details": {"reasoning_tokens": c}}}))
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT cost_nano_cny,error FROM settlements").fetchone() == (p * 2000 + c * 8000, "")

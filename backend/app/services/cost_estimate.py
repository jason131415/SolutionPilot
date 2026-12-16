"""Deterministic Cost Estimate + Delivery Board (Sprint 25, spec §11.2 extension).

Pure derived computation over an existing DeliveryPlan (phases / milestones / WBS /
resources). No new table, no migration:

- cost-estimate: role × person-day rate table -> effort, budget range, critical-path
  duration. Rates are reference market prices and live here as configuration.
- board: groups WBS tasks per phase (swimlanes), computes the critical path and
  summary stats for the delivery kanban view.
"""

# Person-day rates in CNY (reference market prices, configurable).
ROLE_RATES: dict[str, float] = {
    "Project Manager": 2500,
    "Solution Architect": 3000,
    "AI Engineer": 3500,
    "Backend Engineer": 3000,
    "Data Engineer": 2800,
    "QA Engineer": 2000,
    "DevOps Engineer": 3000,
}
DEFAULT_RATE = 2800.0
# Budget range factors around the mid estimate.
LOW_FACTOR = 0.85  # lean, no risk buffer
HIGH_FACTOR = 1.25  # includes management / risk buffer

BUDGET_BASIS = "基于交付计划 WBS 按角色人日 × 参考单价（确定性估算），非正式报价"


def critical_path(wbs: list[dict]) -> tuple[list[str], float]:
    """Longest finish-to-start path over WBS dependencies (days).

    wbs items: {code, duration_days, depends_on: [code...]}. Unknown deps are
    ignored defensively. Returns (ordered codes, total days).
    """
    nodes = {item["code"]: item for item in wbs if item.get("code")}
    duration = {code: float(item.get("duration_days") or 0) for code, item in nodes.items()}
    # longest path via topological DP: earliest_finish = max(pred finish) + dur
    earliest: dict[str, float] = {}
    for code in nodes:
        if code in earliest:
            continue
        stack = [code]
        while stack:
            cur = stack[-1]
            deps = nodes[cur].get("depends_on") or []
            pending = [d for d in deps if d in nodes and d not in earliest]
            if pending:
                stack.append(pending[0])
                continue
            stack.pop()
            pred_finish = max((earliest[d] for d in deps if d in nodes), default=0.0)
            earliest[cur] = pred_finish + duration[cur]

    end_code = max(earliest, key=earliest.__getitem__)
    total = earliest[end_code]

    # reconstruct path
    path_codes: list[str] = []
    cur = end_code
    while True:
        path_codes.append(cur)
        deps = [d for d in (nodes[cur].get("depends_on") or []) if d in nodes]
        if not deps:
            break
        cur = max(deps, key=lambda d: earliest[d])
    path_codes.reverse()
    return path_codes, total


def compute_cost_estimate(wbs: list[dict]) -> dict:
    """Cost estimate derived from WBS owner × duration_days."""
    role_days: dict[str, float] = {}
    for item in wbs:
        owner = (item.get("owner") or "").strip() or "未分配"
        role_days[owner] = role_days.get(owner, 0.0) + float(item.get("duration_days") or 0)

    roles: list[dict] = []
    total_cost = 0.0
    for role, days in sorted(
        role_days.items(), key=lambda kv: -(kv[1] * ROLE_RATES.get(kv[0], DEFAULT_RATE))
    ):
        rate = ROLE_RATES.get(role, DEFAULT_RATE)
        cost = round(days * rate, 2)
        total_cost += cost
        roles.append({"role": role, "days": round(days, 1), "rate": rate, "cost": cost})

    for item in roles:
        item["pct"] = round(item["cost"] / total_cost * 100, 1) if total_cost else 0.0

    mid = round(total_cost)
    return {
        "currency": "CNY",
        "total_effort_days": round(sum(item["days"] for item in roles), 1),
        "roles": roles,
        "cost": {
            "low": round(mid * LOW_FACTOR),
            "mid": mid,
            "high": round(mid * HIGH_FACTOR),
        },
        "basis": BUDGET_BASIS,
        "assumptions": [
            "人日单价为参考市场价（服务端可配置常量），非正式报价",
            "预算区间：低 = 中 × 0.85（无风险缓冲），高 = 中 × 1.25（含管理与风险缓冲）",
            "人力成本不含外部系统授权费、云资源与差旅等第三方费用",
        ],
    }


def build_delivery_board(plan: dict) -> dict:
    """Kanban data: phases, WBS grouped by phase, milestones, critical path, stats."""
    wbs = plan.get("wbs") or []
    phases = plan.get("phases") or []
    milestones = plan.get("milestones") or []

    wbs_by_phase: dict[int, list[dict]] = {}
    for item in wbs:
        phase = int(item.get("phase") or 1)
        wbs_by_phase.setdefault(phase, []).append(item)
    for group in wbs_by_phase.values():
        group.sort(key=lambda i: i.get("code", ""))

    path_codes, critical_days = critical_path(wbs)
    total_days = sum(float(item.get("duration_days") or 0) for item in wbs)

    return {
        "phases": phases,
        "milestones": milestones,
        "wbs_by_phase": {str(k): v for k, v in sorted(wbs_by_phase.items())},
        "critical_path": path_codes,
        "stats": {
            "tasks": len(wbs),
            "total_days": round(total_days, 1),
            "critical_days": round(critical_days, 1),
        },
    }

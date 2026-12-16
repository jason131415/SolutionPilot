"""Sprint 25: P2 cost estimate + D2 delivery board (derived from DeliveryPlan)."""

import uuid

from fastapi.testclient import TestClient

from app.services import cost_estimate


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"CostBoard-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


SAMPLE_CONTENT = (
    "客户需要建立企业级 AI 知识助手，覆盖 5000 名员工。\n"
    "必须集成 SharePoint、Confluence、ERP、CRM 系统。\n"
    "需要支持内部知识问答与文档检索。\n"
    "要求数据不出域，符合安全合规要求。\n"
    "关注私有化部署，预算有限，希望在 3 个月内上线。"
)


def _prepare_and_generate(client: TestClient, pid: str) -> None:
    client.post(f"/api/v1/projects/{pid}/inputs", json={
        "title": "source", "content": SAMPLE_CONTENT, "source": "customer"})
    client.post(f"/api/v1/projects/{pid}/requirements/analyze")
    client.post(f"/api/v1/projects/{pid}/solution/generate")
    client.post(f"/api/v1/projects/{pid}/ai-design/generate")
    client.post(f"/api/v1/projects/{pid}/review")
    resp = client.post(f"/api/v1/projects/{pid}/delivery/generate")
    assert resp.status_code == 200, resp.text


# ---- cost estimate (P2) -----------------------------------------------------


def test_cost_estimate_derived_structure(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare_and_generate(client, pid)
        resp = client.get(f"/api/v1/projects/{pid}/delivery/cost-estimate")
        assert resp.status_code == 200
        body = resp.json()

        assert body["currency"] == "CNY"
        assert body["total_effort_days"] > 0
        assert body["roles"], "roles must be non-empty"
        assert body["basis"]
        assert len(body["assumptions"]) >= 2

        # roles consistent: cost = days * rate, pct sums to ~100, cost descending
        total_cost = 0.0
        pct_sum = 0.0
        prev_cost = float("inf")
        for role in body["roles"]:
            assert role["days"] > 0 and role["rate"] > 0 and role["cost"] > 0
            assert abs(role["cost"] - role["days"] * role["rate"]) < 1.0
            assert role["cost"] <= prev_cost, "roles must be sorted by cost descending"
            prev_cost = role["cost"]
            total_cost += role["cost"]
            pct_sum += role["pct"]
        assert abs(body["cost"]["mid"] - round(total_cost)) <= 1
        assert 99.0 <= pct_sum <= 101.0

        # budget band ordering
        low, mid, high = body["cost"]["low"], body["cost"]["mid"], body["cost"]["high"]
        assert low < mid < high
        assert abs(low - round(mid * 0.85)) <= 1
        assert abs(high - round(mid * 1.25)) <= 1
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_cost_estimate_deterministic(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare_and_generate(client, pid)
        first = client.get(f"/api/v1/projects/{pid}/delivery/cost-estimate").json()
        second = client.get(f"/api/v1/projects/{pid}/delivery/cost-estimate").json()
        assert first == second
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_cost_estimate_404_without_plan(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.get(f"/api/v1/projects/{pid}/delivery/cost-estimate")
        assert resp.status_code == 404
        assert "交付计划" in resp.json()["detail"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_cost_estimate_unknown_role_fallback() -> None:
    wbs = [
        {"code": "WBS-001", "owner": "神秘角色", "duration_days": 2, "depends_on": []},
        {"code": "WBS-002", "owner": "AI Engineer", "duration_days": 3, "depends_on": ["WBS-001"]},
    ]
    est = cost_estimate.compute_cost_estimate(wbs)
    roles = {r["role"]: r for r in est["roles"]}
    assert roles["神秘角色"]["rate"] == cost_estimate.DEFAULT_RATE
    assert roles["AI Engineer"]["rate"] == cost_estimate.ROLE_RATES["AI Engineer"]
    assert est["total_effort_days"] == 5.0


# ---- critical path (pure) ---------------------------------------------------


def test_critical_path_longest_chain() -> None:
    wbs = [
        {"code": "WBS-001", "duration_days": 2, "depends_on": []},
        {"code": "WBS-002", "duration_days": 3, "depends_on": ["WBS-001"]},
        {"code": "WBS-003", "duration_days": 5, "depends_on": ["WBS-001"]},
        {"code": "WBS-004", "duration_days": 2, "depends_on": ["WBS-002", "WBS-003"]},
    ]
    codes, days = cost_estimate.critical_path(wbs)
    # WBS-001 -> WBS-003 -> WBS-004 = 2+5+2 = 9 (vs 2+3+2 = 7)
    assert days == 9
    assert codes == ["WBS-001", "WBS-003", "WBS-004"]


def test_critical_path_unknown_dep_ignored() -> None:
    wbs = [
        {"code": "WBS-001", "duration_days": 2, "depends_on": ["WBS-999"]},
        {"code": "WBS-002", "duration_days": 4, "depends_on": []},
    ]
    codes, days = cost_estimate.critical_path(wbs)
    assert days == 4
    assert codes == ["WBS-002"]


# ---- delivery board (D2) ----------------------------------------------------


def test_board_swimlanes_and_stats(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare_and_generate(client, pid)
        resp = client.get(f"/api/v1/projects/{pid}/delivery/board")
        assert resp.status_code == 200
        body = resp.json()

        assert body["phases"], "phases from plan"
        assert body["milestones"], "milestones from plan"
        assert body["wbs_by_phase"], "swimlanes non-empty"
        assert set(body["wbs_by_phase"].keys()) <= {"1", "2", "3", "4"}

        # every WBS item appears in exactly one swimlane
        flat = [w for group in body["wbs_by_phase"].values() for w in group]
        codes = [w["code"] for w in flat]
        assert len(codes) == len(set(codes))
        assert body["stats"]["tasks"] == len(codes)

        # critical path is a subset of real WBS codes and ordered per deps
        valid = set(codes)
        for code in body["critical_path"]:
            assert code in valid
        assert body["stats"]["critical_days"] > 0
        assert body["stats"]["critical_days"] <= body["stats"]["total_days"]
        # stats.tasks is an int (D-2), not a float
        assert isinstance(body["stats"]["tasks"], int)
        assert body["stats"]["tasks"] == len(codes)
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_board_404_without_plan(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.get(f"/api/v1/projects/{pid}/delivery/board")
        assert resp.status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid}")

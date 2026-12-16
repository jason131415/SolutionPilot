import uuid

from fastapi.testclient import TestClient


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"DeliveryTest-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _add_input(client: TestClient, pid: str, content: str) -> None:
    client.post(
        f"/api/v1/projects/{pid}/inputs",
        json={"title": "source", "content": content, "source": "customer"},
    )


SAMPLE_CONTENT = (
    "客户需要建立企业级 AI 知识助手，覆盖 5000 名员工。\n"
    "必须集成 SharePoint、Confluence、ERP、CRM 系统。\n"
    "需要支持内部知识问答与文档检索。\n"
    "要求数据不出域，符合安全合规要求。\n"
    "客户要求采用私有化部署，预算有限。"
)


def _prepare(client: TestClient, pid: str) -> None:
    _add_input(client, pid, SAMPLE_CONTENT)
    client.post(f"/api/v1/projects/{pid}/requirements/analyze")
    client.post(f"/api/v1/projects/{pid}/clarifications/generate")
    client.post(f"/api/v1/projects/{pid}/risks/generate")
    client.post(f"/api/v1/projects/{pid}/solution/generate")
    client.post(f"/api/v1/projects/{pid}/ai-design/generate")
    client.post(f"/api/v1/projects/{pid}/review")
    client.post(f"/api/v1/projects/{pid}/poc/generate")


# ---- generate (spec §11.2) -------------------------------------------------


def test_generate_delivery_seven_sections(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        resp = client.post(f"/api/v1/projects/{pid}/delivery/generate")
        assert resp.status_code == 200
        plan = resp.json()
        # §11.2 seven outputs
        assert plan["phases"]
        assert plan["milestones"]
        assert plan["wbs"]
        assert plan["dependencies"]
        assert plan["resources"]
        assert plan["risks"]
        assert plan["assumptions"]
        assert plan["status"] == "proposed"

        # phases ordered, structured tasks (no gantt)
        orders = [p["order"] for p in plan["phases"]]
        assert orders == sorted(orders) and len(set(orders)) == len(orders)
        for p in plan["phases"]:
            assert p["name"] and p["duration"] and p["deliverables"]

        # milestones with verifiable criteria
        for m in plan["milestones"]:
            assert m["name"] and m["due_week"] and m["criteria"]

        # M1 criteria renders confirmed/total counts, never object reprs
        # (bug 2026-09-15: f-string used the ORM list, leaking
        #  [<Requirement object at 0x…>] into the UI)
        m1 = next(m for m in plan["milestones"] if m["name"].startswith("M1"))
        assert "[" not in m1["criteria"] and "object at" not in m1["criteria"]
        import re as _re

        match = _re.search(r"当前：(\d+)/(\d+)", m1["criteria"])
        assert match, f"M1 criteria lacks numeric ratio: {m1['criteria']!r}"
        assert int(match.group(1)) <= int(match.group(2))

        # WBS codes unique ascending, deps reference real codes
        codes = [w["code"] for w in plan["wbs"]]
        assert codes == sorted(codes) and len(set(codes)) == len(codes)
        valid = set(codes)
        for w in plan["wbs"]:
            assert w["task"] and w["phase"] in {1, 2, 3, 4} and w["duration_days"] > 0
            for dep in w["depends_on"]:
                assert dep in valid, f"{dep} not in WBS codes"
        # first task has no dependency, others chain
        assert plan["wbs"][0]["depends_on"] == []

        # dependencies consistent with wbs.depends_on
        dep_pairs = {(d["from_wbs"], d["to_wbs"]) for d in plan["dependencies"]}
        for w in plan["wbs"]:
            for dep in w["depends_on"]:
                assert (dep, w["code"]) in dep_pairs

        # resources roles non-empty
        assert any(r["role"] for r in plan["resources"])
        for r in plan["resources"]:
            assert r["count"] >= 1 and r["allocation"]

        # delivery risks reference review finding (unmitigated critical risk)
        risk_text = " ".join(r["name"] for r in plan["risks"])
        assert "数据安全" in risk_text or "未缓解" in risk_text

        # RAG / permission / private deployment tasks present from corpus
        task_text = " ".join(w["task"] for w in plan["wbs"])
        assert "RAG" in task_text
        assert "权限隔离" in task_text
        assert "私有化部署" in task_text
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_generate_delivery_idempotent(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        first = client.post(f"/api/v1/projects/{pid}/delivery/generate").json()
        second = client.post(f"/api/v1/projects/{pid}/delivery/generate").json()
        assert second["id"] == first["id"]
        assert second["wbs"] == first["wbs"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- GET / PUT -------------------------------------------------------------


def test_get_delivery_empty_before_generate(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.get(f"/api/v1/projects/{pid}/delivery")
        assert resp.status_code == 200
        assert resp.json()["plan"] is None
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_update_delivery_fields(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        client.post(f"/api/v1/projects/{pid}/delivery/generate")
        resp = client.put(
            f"/api/v1/projects/{pid}/delivery",
            json={"status": "confirmed", "assumptions": ["自定义假设"], "phases": [{"name": "x"}]},
        )
        assert resp.status_code == 200
        plan = resp.json()
        assert plan["status"] == "confirmed"
        assert plan["assumptions"] == ["自定义假设"]
        # DeliveryPlanRead normalizes phase rows to the frontend contract
        # ({name, order, description, deliverables}).
        assert plan["phases"] == [
            {"name": "x", "order": 1, "description": "", "deliverables": []}
        ]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_update_delivery_missing_404(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.put(f"/api/v1/projects/{pid}/delivery", json={"status": "confirmed"})
        assert resp.status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_update_delivery_invalid_status_422(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        client.post(f"/api/v1/projects/{pid}/delivery/generate")
        resp = client.put(f"/api/v1/projects/{pid}/delivery", json={"status": "nope"})
        assert resp.status_code == 422
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_delivery_project_not_found_404(client: TestClient) -> None:
    assert client.post("/api/v1/projects/nope/delivery/generate").status_code == 404
    assert client.get("/api/v1/projects/nope/delivery").status_code == 404

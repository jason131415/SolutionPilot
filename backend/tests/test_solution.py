import uuid

from fastapi.testclient import TestClient


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"SolTest-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _add_input(client: TestClient, pid: str, content: str) -> None:
    resp = client.post(
        f"/api/v1/projects/{pid}/inputs",
        json={"title": "source", "content": content, "source": "customer"},
    )
    assert resp.status_code == 201


SAMPLE_CONTENT = (
    "客户需要建立企业级 AI 知识助手，覆盖 5000 名员工。\n"
    "必须集成 SharePoint、Confluence、ERP、CRM 系统。\n"
    "需要支持内部知识问答与文档检索。\n"
    "要求数据不出域，符合安全合规要求。\n"
    "关注私有化部署。\n"
    "预算有限，希望在 3 个月内上线。"
)


def _prepare(client: TestClient, pid: str) -> None:
    _add_input(client, pid, SAMPLE_CONTENT)
    assert client.post(f"/api/v1/projects/{pid}/requirements/analyze").status_code == 201
    client.post(f"/api/v1/projects/{pid}/clarifications/generate")
    client.post(f"/api/v1/projects/{pid}/risks/generate")


# ---- blueprint generate ---------------------------------------------------


def test_generate_blueprint_sections_and_components(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        resp = client.post(f"/api/v1/projects/{pid}/solution/generate")
        assert resp.status_code == 200
        body = resp.json()
        bp = body["blueprint"]
        assert bp["project_id"] == pid
        # spec §7 10 sections all populated
        assert bp["business_goal"]
        assert bp["design_principles"]
        assert bp["solution_overview"]
        assert bp["key_integrations"]
        assert bp["security_approach"]
        assert bp["deployment_approach"]
        assert bp["ai_approach"]
        assert bp["key_assumptions"]
        assert bp["open_decisions"]
        # integrations detected from corpus (list[str] per LLM schema)
        names = {i if isinstance(i, str) else i["name"] for i in bp["key_integrations"]}
        assert {"SharePoint", "Confluence", "ERP", "CRM"} <= names
        # "关注私有化部署" and residency constraints do not choose topology.
        assert "待客户确认" in bp["deployment_approach"]
        assert "RBAC" in bp["security_approach"]
        # components with type (spec §7.1) and traceability (spec §9)
        comps = body["components"]
        assert len(comps) >= 4
        types = {c["type"] for c in comps}
        assert {"data", "ai", "integration", "security"} <= types
        for c in comps:
            assert c["name"]
            assert c["status"] == "proposed"
            for rid in c["related_requirement_ids"]:
                r = client.get(f"/api/v1/projects/{pid}/requirements").json()
                assert any(x["id"] == rid for x in r)
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_generate_blueprint_is_idempotent(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        first = client.post(f"/api/v1/projects/{pid}/solution/generate").json()
        second = client.post(f"/api/v1/projects/{pid}/solution/generate").json()
        assert len(second["created_components"]) == 0
        assert len(second["components"]) == len(first["components"])
        assert [c["id"] for c in second["components"]] == [c["id"] for c in first["components"]]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_open_decisions_derive_from_open_clarifications(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        # sparse input: requirements only, leaves budget/timeline uncovered
        _add_input(client, pid, "客户需要建立企业级 AI 知识助手，支持内部知识问答。")
        client.post(f"/api/v1/projects/{pid}/requirements/analyze")
        clars = client.post(f"/api/v1/projects/{pid}/clarifications/generate").json()
        assert clars  # open clarifications produced
        bp = client.post(f"/api/v1/projects/{pid}/solution/generate").json()["blueprint"]
        open_qs = {c["question"] for c in clars if c["status"] == "open"}
        assert open_qs and open_qs <= set(bp["open_decisions"])
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- solution GET / PUT ---------------------------------------------------


def test_get_solution_empty_before_generate(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.get(f"/api/v1/projects/{pid}/solution")
        assert resp.status_code == 200
        body = resp.json()
        assert body["blueprint"] is None
        assert body["components"] == []
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_update_blueprint_fields(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        client.post(f"/api/v1/projects/{pid}/solution/generate")
        resp = client.put(
            f"/api/v1/projects/{pid}/solution",
            json={"business_goal": "新的商业目标", "design_principles": ["原则A", "原则B"]},
        )
        assert resp.status_code == 200
        bp = resp.json()
        assert bp["business_goal"] == "新的商业目标"
        assert bp["design_principles"] == ["原则A", "原则B"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_update_blueprint_missing_404(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.put(f"/api/v1/projects/{pid}/solution", json={"business_goal": "x"})
        assert resp.status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- components CRUD ------------------------------------------------------


def test_components_crud(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        # create
        created = client.post(
            f"/api/v1/projects/{pid}/components",
            json={
                "name": "API Backend",
                "type": "backend",
                "description": "业务 API",
                "responsibility": "API 层",
                "technology": "FastAPI",
            },
        )
        assert created.status_code == 201
        cid = created.json()["id"]
        # list
        listed = client.get(f"/api/v1/projects/{pid}/components").json()
        assert any(c["id"] == cid for c in listed)
        # update
        updated = client.put(
            f"/api/v1/projects/{pid}/components/{cid}",
            json={"status": "confirmed", "technology": "FastAPI + Redis"},
        )
        assert updated.status_code == 200
        assert updated.json()["status"] == "confirmed"
        assert updated.json()["technology"] == "FastAPI + Redis"
        # delete
        assert client.delete(f"/api/v1/projects/{pid}/components/{cid}").status_code == 204
        assert client.get(f"/api/v1/projects/{pid}/components").json() == []
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_component_invalid_type_422(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.post(
            f"/api/v1/projects/{pid}/components",
            json={"name": "Bad", "type": "quantum"},
        )
        assert resp.status_code == 422
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_component_cross_project_404(client: TestClient) -> None:
    pid_a = _make_project(client)
    pid_b = _make_project(client)
    try:
        cid = client.post(
            f"/api/v1/projects/{pid_a}/components",
            json={"name": "A", "type": "frontend"},
        ).json()["id"]
        assert client.put(
            f"/api/v1/projects/{pid_b}/components/{cid}", json={"status": "confirmed"}
        ).status_code == 404
        assert client.delete(f"/api/v1/projects/{pid_b}/components/{cid}").status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid_a}")
        client.delete(f"/api/v1/projects/{pid_b}")

import re
import uuid

from fastapi.testclient import TestClient


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"PoCTest-{uuid.uuid4().hex[:8]}"}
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
    "关注私有化部署，预算有限，希望在 3 个月内上线。"
)


def _prepare(client: TestClient, pid: str) -> None:
    _add_input(client, pid, SAMPLE_CONTENT)
    client.post(f"/api/v1/projects/{pid}/requirements/analyze")
    client.post(f"/api/v1/projects/{pid}/clarifications/generate")
    client.post(f"/api/v1/projects/{pid}/risks/generate")
    client.post(f"/api/v1/projects/{pid}/solution/generate")
    client.post(f"/api/v1/projects/{pid}/ai-design/generate")


# ---- generate (spec §11.1) -------------------------------------------------


def test_generate_poc_sections_and_verifiable_targets(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        resp = client.post(f"/api/v1/projects/{pid}/poc/generate")
        assert resp.status_code == 200
        body = resp.json()
        poc = body["poc"]
        # §11.1 seven sections
        assert poc["objective"]
        assert poc["scope"]
        assert poc["out_of_scope"]
        assert poc["environment"]
        assert poc["data"]
        assert poc["users"]
        assert poc["integrations"]
        # Draft scope follows technical requirements and trusted topology.
        joined = " ".join(poc["scope"])
        assert "AI 能力" in joined
        assert "私有化部署" not in joined
        assert "部署拓扑待确认" in poc["environment"]
        # Order-insensitive: `integrations` comes from the blueprint's first two
        # key_integrations, whose ordering can vary with the rule-engine match.
        # Indexing [0] made this flaky (seen twice in full-suite runs) when the
        # read-path integration was not first; `any` keeps the intent (the PoC
        # includes the read path) without depending on order.
        assert any("只读" in i.get("scope", "") for i in poc["integrations"])
        # out-of-scope derived from unused capabilities
        assert any("微调" in s or "Agent" in s for s in poc["out_of_scope"])
        # test cases with verifiable targets (§11.1: no vague "效果良好")
        cases = body["test_cases"]
        assert len(cases) >= 3
        codes = [c["code"] for c in cases]
        assert codes == sorted(codes) and len(set(codes)) == len(codes)
        for c in cases:
            assert c["target"], f"target missing for {c['code']}"
            assert re.search(r"(\d+\s*(%|秒|条|个|天|次|分钟)|通过)", c["target"]), (
                f"target not verifiable: {c['target']}"
            )
            assert c["metric"] and c["test_method"] and c["scenario"]
            assert c["status"] == "pending"
        # Each case has a structured requirement link.
        assert all(c["related_requirement_ids"] for c in cases)
        scenarios = " ".join(c["scenario"] for c in cases)
        assert "AI 能力" in scenarios
        assert "集成读路径" in scenarios
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_generate_poc_idempotent(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        first = client.post(f"/api/v1/projects/{pid}/poc/generate").json()
        second = client.post(f"/api/v1/projects/{pid}/poc/generate").json()
        assert second["poc"]["id"] == first["poc"]["id"]
        assert len(second["test_cases"]) == len(first["test_cases"])
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- GET / PUT -------------------------------------------------------------


def test_get_poc_empty_before_generate(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.get(f"/api/v1/projects/{pid}/poc")
        assert resp.status_code == 200
        body = resp.json()
        assert body["poc"] is None
        assert body["test_cases"] == []
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_update_poc_fields(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        client.post(f"/api/v1/projects/{pid}/poc/generate")
        resp = client.put(
            f"/api/v1/projects/{pid}/poc",
            json={"objective": "新目标", "status": "confirmed", "scope": ["A", "B"]},
        )
        assert resp.status_code == 200
        poc = resp.json()
        assert poc["objective"] == "新目标"
        assert poc["status"] == "confirmed"
        assert poc["scope"] == ["A", "B"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_update_poc_missing_404(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.put(f"/api/v1/projects/{pid}/poc", json={"objective": "x"})
        assert resp.status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- test case CRUD --------------------------------------------------------


def test_test_case_status_flow(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        cases = client.post(f"/api/v1/projects/{pid}/poc/generate").json()["test_cases"]
        tc_id = cases[0]["id"]
        # pending → executed → passed
        resp = client.put(
            f"/api/v1/projects/{pid}/poc/test-cases/{tc_id}", json={"status": "executed"}
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "executed"
        resp = client.put(
            f"/api/v1/projects/{pid}/poc/test-cases/{tc_id}",
            json={"status": "passed", "target": "≥ 95%（更新）"},
        )
        assert resp.json()["status"] == "passed"
        assert resp.json()["target"] == "≥ 95%（更新）"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_test_case_invalid_status_422(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        tc_id = client.post(f"/api/v1/projects/{pid}/poc/generate").json()["test_cases"][0]["id"]
        resp = client.put(
            f"/api/v1/projects/{pid}/poc/test-cases/{tc_id}", json={"status": "nope"}
        )
        assert resp.status_code == 422
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_test_case_create_and_delete(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        client.post(f"/api/v1/projects/{pid}/poc/generate")
        created = client.post(
            f"/api/v1/projects/{pid}/poc/test-cases",
            json={
                "scenario": "自定义场景",
                "metric": "成功率",
                "target": "= 100%",
                "test_method": "手工验证",
            },
        )
        assert created.status_code == 201
        tc_id = created.json()["id"]
        assert created.json()["code"].startswith("TC-")
        assert client.delete(f"/api/v1/projects/{pid}/poc/test-cases/{tc_id}").status_code == 204
        assert client.get(f"/api/v1/projects/{pid}/poc").json()["test_cases"] != []
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_create_test_case_requires_poc_404(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.post(
            f"/api/v1/projects/{pid}/poc/test-cases",
            json={"scenario": "s", "metric": "m", "target": "t"},
        )
        assert resp.status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_poc_project_not_found_404(client: TestClient) -> None:
    assert client.post("/api/v1/projects/nope/poc/generate").status_code == 404

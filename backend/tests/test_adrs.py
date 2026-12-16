import uuid

from fastapi.testclient import TestClient


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"ADRTest-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _seed(client: TestClient, pid: str) -> None:
    # customer input
    client.post(
        f"/api/v1/projects/{pid}/inputs",
        json={
            "title": "source",
            "content": (
                "客户需要建立企业级 AI 知识助手，覆盖 5000 名员工。\n"
                "必须集成 SharePoint、Confluence、ERP、CRM 系统。\n"
                "支持内部知识问答与文档检索。\n"
                "要求数据不出域，符合安全合规要求，关注权限控制。\n"
                "私有化部署，预算有限。"
            ),
            "source": "customer",
        },
    )
    # requirements
    client.post(f"/api/v1/projects/{pid}/requirements/analyze")
    # blueprint + components (generated from requirements)
    resp = client.post(f"/api/v1/projects/{pid}/solution/generate")
    assert resp.status_code == 200, resp.text[:200]
    components = resp.json()["components"]
    assert components, "expected generated components"
    # ai design (required by ADR generator)
    client.post(
        f"/api/v1/projects/{pid}/ai-design/generate",
        json={},
    )
    # poc
    client.post(f"/api/v1/projects/{pid}/poc/generate")
    # delivery
    client.post(f"/api/v1/projects/{pid}/delivery/generate")


def test_adr_generate_and_crud(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _seed(client, pid)
        # generate
        resp = client.post(f"/api/v1/projects/{pid}/adrs/generate")
        assert resp.status_code == 201
        adrs = resp.json()
        assert len(adrs) >= 1
        first = adrs[0]
        for field in ["id", "project_id", "code", "title", "context", "decision",
                      "alternatives", "reason", "impact", "status", "related_component_ids"]:
            assert field in first, field
        assert first["status"] == "proposed"
        assert first["code"].startswith("ADR-")

        # idempotent re-generate
        again = client.post(f"/api/v1/projects/{pid}/adrs/generate").json()
        assert len(again) == 0

        # get / update / accept
        adr_id = first["id"]
        got = client.get(f"/api/v1/projects/{pid}/adrs/{adr_id}").json()
        assert got["id"] == adr_id
        updated = client.put(
            f"/api/v1/projects/{pid}/adrs/{adr_id}",
            json={"decision": "updated decision"},
        ).json()
        assert updated["decision"] == "updated decision"
        accepted = client.post(f"/api/v1/projects/{pid}/adrs/{adr_id}/accept").json()
        assert accepted["status"] == "accepted"

        # delete
        assert client.delete(f"/api/v1/projects/{pid}/adrs/{adr_id}").status_code == 204
        assert client.get(f"/api/v1/projects/{pid}/adrs/{adr_id}").status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_adr_requires_ai_design(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.post(f"/api/v1/projects/{pid}/adrs/generate")
        assert resp.status_code == 422
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_traceability_full_chain(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _seed(client, pid)
        client.post(f"/api/v1/projects/{pid}/adrs/generate")
        tr = client.get(f"/api/v1/projects/{pid}/traceability").json()
        for key in ["requirements", "components", "adrs", "poc_test_cases", "wbs"]:
            assert key in tr and isinstance(tr[key], list), key

        # at least one component links to a requirement code
        rq_codes = {r["code"] for r in tr["requirements"]}
        comp_links = {c for node in tr["components"] for c in node["related"]}
        assert comp_links and comp_links <= rq_codes

        # every node carries code/title/status/related
        for layer in ["requirements", "components", "adrs", "poc_test_cases", "wbs"]:
            for node in tr[layer]:
                assert node["code"] and node["title"]
                assert isinstance(node["related"], list)

        # chain example exists: at least one ADR links to a component code
        adr_links = {c for node in tr["adrs"] for c in node["related"]}
        assert adr_links
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_adr_404_cross_project(client: TestClient) -> None:
    pid = _make_project(client)
    other = _make_project(client)
    try:
        _seed(client, pid)
        client.post(f"/api/v1/projects/{pid}/adrs/generate")
        adr_id = client.get(f"/api/v1/projects/{pid}/adrs").json()[0]["id"]
        assert client.get(f"/api/v1/projects/{other}/adrs/{adr_id}").status_code == 404
        assert client.get("/api/v1/projects/nope/traceability").status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid}")
        client.delete(f"/api/v1/projects/{other}")


def test_adr_batch_codes_are_unique(client: TestClient) -> None:
    """Sprint 30 阶段 1.4 regression: a batch generate must not reuse one code.

    `generate_adrs` used to call `_next_code(db, project_id)` per draft inside the
    insert loop. `func.max(code)` cannot see rows already added to the same
    unflushed Session, so every ADR in the batch received the SAME code — live
    data held 7 ADRs all numbered ADR-001 with 7 different titles. Numbering is
    now pre-computed once and incremented locally, with a DB unique constraint
    (uq_adrs_project_code) as the backstop.
    """
    pid = _make_project(client)
    try:
        _seed(client, pid)
        resp = client.post(f"/api/v1/projects/{pid}/adrs/generate")
        assert resp.status_code == 201
        adrs = resp.json()
        assert len(adrs) > 1, "need a real batch to exercise the numbering"

        codes = [a["code"] for a in adrs]
        assert len(set(codes)) == len(codes), f"duplicate ADR codes in one batch: {codes}"
        # sequential from ADR-001, zero-padded to 3 digits
        assert codes == [f"ADR-{i:03d}" for i in range(1, len(codes) + 1)], codes

        # a re-generate must keep codes unique across the whole project
        before = {a["code"] for a in client.get(f"/api/v1/projects/{pid}/adrs").json()}
        client.post(f"/api/v1/projects/{pid}/adrs/generate")
        after = [a["code"] for a in client.get(f"/api/v1/projects/{pid}/adrs").json()]
        assert len(set(after)) == len(after), f"duplicate codes after re-generate: {after}"
        assert before.issubset(set(after))
    finally:
        client.delete(f"/api/v1/projects/{pid}")

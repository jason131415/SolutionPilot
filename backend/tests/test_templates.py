import uuid

from fastapi.testclient import TestClient


def _unique(prefix: str = "Tpl") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _make_project(client: TestClient, name: str) -> str:
    resp = client.post(
        "/api/v1/projects",
        json={"name": name, "customer": "Acme", "industry": "Manufacturing"},
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _seed_project_content(client: TestClient, pid: str) -> None:
    """Create two requirements, one linked component, a blueprint and an AI design."""
    r1 = client.post(
        f"/api/v1/projects/{pid}/requirements",
        json={
            "title": "企业级知识问答",
            "category": "functional",
            "priority": "P0",
            "description": "5000 员工可用内部知识问答",
        },
    ).json()
    r2 = client.post(
        f"/api/v1/projects/{pid}/requirements",
        json={"title": "私有化部署", "category": "constraint", "priority": "P1"},
    ).json()

    client.post(
        f"/api/v1/projects/{pid}/components",
        json={
            "name": "RAG 检索服务",
            "type": "ai",
            "description": "混合检索",
            "related_requirement_ids": [r1["id"], r2["id"]],
        },
    )

    # blueprint PUT is 404 until a row exists -> generate (rule-engine fallback
    # creates it), then overwrite the fields under test
    assert client.post(f"/api/v1/projects/{pid}/solution/generate").status_code == 200
    resp = client.put(
        f"/api/v1/projects/{pid}/solution",
        json={
            "business_goal": "让 5000 员工通过统一入口获得准确知识",
            "design_principles": ["数据不出域", "私有化优先"],
            "key_integrations": [{"name": "SharePoint", "purpose": "文档同步"}],
            "ai_approach": "本地模型 + RAG",
        },
    )
    assert resp.status_code == 200

    # AI design: same create-then-update pattern
    assert client.post(f"/api/v1/projects/{pid}/ai-design/generate").status_code == 200
    resp = client.put(
        f"/api/v1/projects/{pid}/ai-design",
        json={
            "capabilities": ["llm", "rag"],
            "model_strategy": "本地小模型",
            "rag_strategy": "混合检索 + Rerank",
        },
    )
    assert resp.status_code == 200


def test_create_template_from_project(client: TestClient) -> None:
    pid = _make_project(client, _unique())
    try:
        _seed_project_content(client, pid)
        resp = client.post(
            "/api/v1/templates",
            json={
                "name": "企业 AI 知识助手模板",
                "description": "私有化知识问答",
                "industry": "Manufacturing",
                "project_id": pid,
            },
        )
        assert resp.status_code == 201
        body = resp.json()
        assert body["name"] == "企业 AI 知识助手模板"
        assert body["source_project_id"] == pid
        snap = body["snapshot"]
        assert len(snap["requirements"]) == 2
        assert snap["blueprint"]["business_goal"].startswith("让 5000")
        assert snap["blueprint"]["key_integrations"] == [
            {"name": "SharePoint", "purpose": "文档同步"}
        ]
        comp = next(
            c for c in snap["components"] if c["name"] == "RAG 检索服务"
        )
        assert comp["name"] == "RAG 检索服务"
        # requirement links captured as titles
        assert set(comp["requirement_titles"]) == {"企业级知识问答", "私有化部署"}
        assert snap["ai_design"]["model_strategy"] == "本地小模型"

        # cleanup template
        client.delete(f"/api/v1/templates/{body['id']}")
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_create_template_empty_project_422(client: TestClient) -> None:
    pid = _make_project(client, _unique())
    try:
        resp = client.post(
            "/api/v1/templates",
            json={"name": "空模板", "project_id": pid},
        )
        assert resp.status_code == 422
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_create_template_missing_project_404(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/templates",
        json={"name": "x", "project_id": str(uuid.uuid4())},
    )
    assert resp.status_code == 404


def test_list_and_get_template(client: TestClient) -> None:
    pid = _make_project(client, _unique())
    tpl_id = None
    try:
        _seed_project_content(client, pid)
        tpl_id = client.post(
            "/api/v1/templates",
            json={"name": _unique("T"), "project_id": pid},
        ).json()["id"]

        resp = client.get("/api/v1/templates")
        assert resp.status_code == 200
        assert any(t["id"] == tpl_id for t in resp.json())

        resp = client.get(f"/api/v1/templates/{tpl_id}")
        assert resp.status_code == 200
        assert resp.json()["id"] == tpl_id

        resp = client.get(f"/api/v1/templates/{uuid.uuid4()}")
        assert resp.status_code == 404
    finally:
        if tpl_id:
            client.delete(f"/api/v1/templates/{tpl_id}")
        client.delete(f"/api/v1/projects/{pid}")


def test_instantiate_project_from_template(client: TestClient) -> None:
    src = _make_project(client, _unique("Src"))
    tpl_id = None
    new_pid = None
    try:
        _seed_project_content(client, src)
        tpl_id = client.post(
            "/api/v1/templates",
            json={"name": "知识助手模板", "industry": "Manufacturing", "project_id": src},
        ).json()["id"]

        resp = client.post(
            f"/api/v1/templates/{tpl_id}/instantiate",
            json={
                "name": "新客户知识助手",
                "customer": "NewCo",
                "industry": "Finance",
                "background": "从模板起步",
            },
        )
        assert resp.status_code == 201
        new_pid = resp.json()["id"]
        assert resp.json()["name"] == "新客户知识助手"
        assert resp.json()["industry"] == "Finance"  # payload wins over template

        # requirements re-numbered RQ-001.., source_type=template
        reqs = client.get(f"/api/v1/projects/{new_pid}/requirements").json()
        assert [r["code"] for r in reqs] == ["RQ-001", "RQ-002"]
        assert all(r["source_type"] == "template" for r in reqs)
        assert all(r["status"] == "proposed" for r in reqs)

        # blueprint instantiated
        sol = client.get(f"/api/v1/projects/{new_pid}/solution").json()
        assert sol["blueprint"] is not None
        assert sol["blueprint"]["business_goal"] == "让 5000 员工通过统一入口获得准确知识"
        assert sol["blueprint"]["human_edited"] is False

        # component requirement links re-mapped to the new requirement ids
        comps = client.get(f"/api/v1/projects/{new_pid}/components").json()
        rag = next(c for c in comps if c["name"] == "RAG 检索服务")
        assert set(rag["related_requirement_ids"]) == {reqs[0]["id"], reqs[1]["id"]}

        # ai design instantiated
        ai = client.get(f"/api/v1/projects/{new_pid}/ai-design").json()
        assert ai is not None
        assert ai["rag_strategy"] == "混合检索 + Rerank"

        # industry fallback: instantiate again without industry -> template industry
        resp2 = client.post(
            f"/api/v1/templates/{tpl_id}/instantiate",
            json={"name": "回退行业项目"},
        )
        pid2 = resp2.json()["id"]
        assert resp2.json()["industry"] == "Manufacturing"
        client.delete(f"/api/v1/projects/{pid2}")
    finally:
        if new_pid:
            client.delete(f"/api/v1/projects/{new_pid}")
        if tpl_id:
            client.delete(f"/api/v1/templates/{tpl_id}")
        client.delete(f"/api/v1/projects/{src}")


def test_instantiate_template_not_found(client: TestClient) -> None:
    resp = client.post(
        f"/api/v1/templates/{uuid.uuid4()}/instantiate",
        json={"name": "x"},
    )
    assert resp.status_code == 404


def test_delete_template(client: TestClient) -> None:
    pid = _make_project(client, _unique())
    try:
        _seed_project_content(client, pid)
        tpl_id = client.post(
            "/api/v1/templates",
            json={"name": "待删除", "project_id": pid},
        ).json()["id"]
        resp = client.delete(f"/api/v1/templates/{tpl_id}")
        assert resp.status_code == 204
        assert client.get(f"/api/v1/templates/{tpl_id}").status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_template_requirement_remap_skips_unmatched(client: TestClient) -> None:
    """Component links to titles missing in the snapshot are dropped safely."""
    src = _make_project(client, _unique("Src"))
    tpl_id = None
    new_pid = None
    try:
        r1 = client.post(
            f"/api/v1/projects/{src}/requirements",
            json={"title": "唯一需求", "category": "functional", "priority": "P1"},
        ).json()
        client.post(
            f"/api/v1/projects/{src}/components",
            json={
                "name": "网关",
                "type": "backend",
                "related_requirement_ids": [r1["id"]],
            },
        )
        tpl_id = client.post(
            "/api/v1/templates",
            json={"name": "映射测试", "project_id": src},
        ).json()["id"]

        resp = client.post(
            f"/api/v1/templates/{tpl_id}/instantiate",
            json={"name": "映射目标"},
        )
        new_pid = resp.json()["id"]
        reqs = client.get(f"/api/v1/projects/{new_pid}/requirements").json()
        comps = client.get(f"/api/v1/projects/{new_pid}/components").json()
        assert len(comps) == 1
        assert comps[0]["related_requirement_ids"] == [reqs[0]["id"]]
    finally:
        if new_pid:
            client.delete(f"/api/v1/projects/{new_pid}")
        if tpl_id:
            client.delete(f"/api/v1/templates/{tpl_id}")
        client.delete(f"/api/v1/projects/{src}")


def test_template_versioning(client: TestClient) -> None:
    """Same-name re-save creates v1/v2; list returns latest only; versions lists both."""
    pid = _make_project(client, _unique())
    ids: list[str] = []
    try:
        _seed_project_content(client, pid)
        r1 = client.post(
            "/api/v1/templates", json={"name": "版本模板", "project_id": pid}
        ).json()
        r2 = client.post(
            "/api/v1/templates", json={"name": "版本模板", "project_id": pid}
        ).json()
        assert r1["version"] == 1
        assert r2["version"] == 2
        assert r1["group_key"] == r2["group_key"]
        ids = [r1["id"], r2["id"]]

        # list returns only the latest per family
        lst = client.get("/api/v1/templates").json()
        assert not any(t["id"] == r1["id"] for t in lst)
        assert any(t["id"] == r2["id"] and t["version"] == 2 for t in lst)

        # versions endpoint returns both, newest first
        vers = client.get(f"/api/v1/templates/{r2['id']}/versions").json()
        assert [v["version"] for v in vers] == [2, 1]
        assert {v["id"] for v in vers} == set(ids)

        # instantiate from an old version row still works
        resp = client.post(
            f"/api/v1/templates/{r1['id']}/instantiate", json={"name": "v1 实例"}
        )
        assert resp.status_code == 201
        client.delete(f"/api/v1/projects/{resp.json()['id']}")
    finally:
        for tid in ids:
            client.delete(f"/api/v1/templates/{tid}")
        client.delete(f"/api/v1/projects/{pid}")


def test_template_diff(client: TestClient) -> None:
    """Instantiated project diffs against source template; missing items show up."""
    src = _make_project(client, _unique("Src"))
    tpl_id = None
    new_pid = None
    try:
        _seed_project_content(client, src)
        tpl_id = client.post(
            "/api/v1/templates",
            json={"name": "差异对比模板", "project_id": src},
        ).json()["id"]
        resp = client.post(
            f"/api/v1/templates/{tpl_id}/instantiate",
            json={"name": "差异对比实例"},
        )
        assert resp.status_code == 201
        new_pid = resp.json()["id"]
        # project records its source template
        assert resp.json()["source_template_id"] == tpl_id

        # pristine: everything inherited
        diff = client.get(f"/api/v1/projects/{new_pid}/template-diff").json()
        assert diff["template_name"] == "差异对比模板"
        assert diff["completion"] == 1.0
        assert diff["requirements"]["template_count"] == 2
        assert diff["requirements"]["matched"] == 2
        assert diff["requirements"]["missing"] == []
        # solution generate may auto-create extra components -> compare relatively
        assert diff["components"]["template_count"] >= 1
        assert diff["components"]["matched"] == diff["components"]["template_count"]
        assert diff["components"]["missing"] == []
        assert diff["blueprint"]["inherited"] == diff["blueprint"]["total"]
        assert diff["ai_design"]["inherited"] == diff["ai_design"]["total"]

        # delete one requirement + one blueprint section -> diff exposes gaps
        reqs = client.get(f"/api/v1/projects/{new_pid}/requirements").json()
        assert client.delete(
            f"/api/v1/projects/{new_pid}/requirements/{reqs[0]['id']}"
        ).status_code == 204
        client.put(
            f"/api/v1/projects/{new_pid}/solution",
            json={"business_goal": None, "ai_approach": "本地模型 + RAG"},
        )
        diff2 = client.get(f"/api/v1/projects/{new_pid}/template-diff").json()
        assert diff2["requirements"]["matched"] == 1
        assert len(diff2["requirements"]["missing"]) == 1
        assert diff2["completion"] < 1.0
        assert "business_goal" in diff2["blueprint"]["missing_sections"]
    finally:
        if new_pid:
            client.delete(f"/api/v1/projects/{new_pid}")
        if tpl_id:
            client.delete(f"/api/v1/templates/{tpl_id}")
        client.delete(f"/api/v1/projects/{src}")


def test_template_diff_not_from_template(client: TestClient) -> None:
    pid = _make_project(client, _unique())
    try:
        resp = client.get(f"/api/v1/projects/{pid}/template-diff")
        assert resp.status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid}")

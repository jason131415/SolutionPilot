import uuid

from fastapi.testclient import TestClient


def _unique(prefix: str = "Arch") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def test_architecture_graph_empty_project(client: TestClient) -> None:
    pid = client.post("/api/v1/projects", json={"name": _unique()}).json()["id"]
    try:
        resp = client.get(f"/api/v1/projects/{pid}/architecture-graph")
        assert resp.status_code == 200
        body = resp.json()
        assert body["stats"] == {
            "components": 0,
            "linked_components": 0,
            "requirements": 0,
            "integrations": 0,
        }
        assert body["nodes"] == {}
        assert body["edges"] == []
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_architecture_graph_with_components_and_links(client: TestClient) -> None:
    pid = client.post("/api/v1/projects", json={"name": _unique()}).json()["id"]
    try:
        r1 = client.post(
            f"/api/v1/projects/{pid}/requirements",
            json={"title": "问答", "category": "functional", "priority": "P0"},
        ).json()
        r2 = client.post(
            f"/api/v1/projects/{pid}/requirements",
            json={"title": "权限", "category": "security", "priority": "P1"},
        ).json()
        client.post(
            f"/api/v1/projects/{pid}/components",
            json={
                "name": "RAG 服务",
                "type": "ai",
                "related_requirement_ids": [r1["id"]],
            },
        )
        client.post(
            f"/api/v1/projects/{pid}/components",
            json={
                "name": "网关",
                "type": "backend",
                "related_requirement_ids": [r2["id"]],
            },
        )

        resp = client.get(f"/api/v1/projects/{pid}/architecture-graph")
        assert resp.status_code == 200
        body = resp.json()

        assert body["stats"]["components"] == 2
        assert body["stats"]["linked_components"] == 2
        assert body["stats"]["requirements"] == 2

        ai_nodes = body["nodes"]["ai"]
        assert ai_nodes[0]["name"] == "RAG 服务"
        backend_nodes = body["nodes"]["backend"]
        assert backend_nodes[0]["name"] == "网关"

        # edges carry requirement codes
        assert len(body["edges"]) == 2
        codes = {e["requirement_code"] for e in body["edges"]}
        assert codes == {"RQ-001", "RQ-002"}

        # full requirement list (id/code/title + detail fields) for the SVG
        # traceability column and the click-to-inspect dialog
        assert len(body["requirements"]) == 2
        req_by_code = {r["code"]: r for r in body["requirements"]}
        assert set(req_by_code) == {"RQ-001", "RQ-002"}
        assert req_by_code["RQ-001"]["title"] == "问答"
        assert req_by_code["RQ-002"]["title"] == "权限"
        assert all({"id", "code", "title"} <= set(r) for r in body["requirements"])
        assert req_by_code["RQ-001"]["priority"] == "P0"
        assert req_by_code["RQ-001"]["status"] == "proposed"
        assert "category" in req_by_code["RQ-001"]

        # component nodes carry detail fields for hover / inspect
        assert ai_nodes[0]["description"] is None
        assert "responsibility" in ai_nodes[0]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_architecture_graph_integrations_from_blueprint(client: TestClient) -> None:
    pid = client.post("/api/v1/projects", json={"name": _unique()}).json()["id"]
    try:
        client.post(
            f"/api/v1/projects/{pid}/requirements",
            json={"title": "集成", "category": "integration", "priority": "P1"},
        )
        assert client.post(f"/api/v1/projects/{pid}/solution/generate").status_code == 200
        client.put(
            f"/api/v1/projects/{pid}/solution",
            json={
                "key_integrations": [
                    {"name": "SharePoint", "purpose": "文档同步"},
                    {"name": "ERP", "purpose": "主数据"},
                ]
            },
        )
        resp = client.get(f"/api/v1/projects/{pid}/architecture-graph")
        body = resp.json()
        assert body["stats"]["integrations"] == 2
        names = {i["name"] for i in body["integrations"]}
        assert names == {"SharePoint", "ERP"}
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_review_trend_series(client: TestClient) -> None:
    pid = client.post("/api/v1/projects", json={"name": _unique()}).json()["id"]
    try:
        client.post(
            f"/api/v1/projects/{pid}/requirements",
            json={"title": "r", "category": "functional", "priority": "P1"},
        )
        assert client.post(f"/api/v1/projects/{pid}/solution/generate").status_code == 200

        r1 = client.post(f"/api/v1/projects/{pid}/review").json()
        r2 = client.post(f"/api/v1/projects/{pid}/review").json()

        resp = client.get(f"/api/v1/projects/{pid}/review-trend")
        assert resp.status_code == 200
        body = resp.json()
        assert body["count"] == 2
        assert [s["id"] for s in body["series"]] == [r1["id"], r2["id"]]
        assert "overall_score" in body["series"][0]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_architecture_not_found(client: TestClient) -> None:
    resp = client.get(f"/api/v1/projects/{uuid.uuid4()}/architecture-graph")
    assert resp.status_code == 404
    resp = client.get(f"/api/v1/projects/{uuid.uuid4()}/review-trend")
    assert resp.status_code == 404

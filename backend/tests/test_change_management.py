import uuid

from fastapi.testclient import TestClient


def _unique(prefix: str = "CR") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _make_project(client: TestClient) -> str:
    pid = client.post(
        "/api/v1/projects", json={"name": _unique("P"), "customer": "Acme"}
    ).json()["id"]
    return pid


def _make_requirement(client: TestClient, pid: str, title: str = "知识问答") -> dict:
    return client.post(
        f"/api/v1/projects/{pid}/requirements",
        json={"title": title, "category": "functional", "priority": "P1"},
    ).json()


def test_create_change_request_with_old_values(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        rq = _make_requirement(client, pid)
        resp = client.post(
            f"/api/v1/projects/{pid}/changes",
            json={
                "title": "提高响应优先级",
                "change_type": "priority_change",
                "rationale": "客户要求 P95 响应优先",
                "target_requirement_id": rq["id"],
                "changes": [{"field": "priority", "new_value": "P0"}],
            },
        )
        assert resp.status_code == 201
        body = resp.json()
        assert body["code"] == "CR-001"
        assert body["status"] == "proposed"
        assert body["changes"] == [
            {"field": "priority", "old_value": "P1", "new_value": "P0"}
        ]
        assert body["impact"]["summary"]  # impact snapshot present
        # cleanup
        client.delete(f"/api/v1/projects/{pid}/changes/{body['id']}")
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_create_change_requires_valid_type(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.post(
            f"/api/v1/projects/{pid}/changes",
            json={"title": "x", "change_type": "bogus"},
        )
        assert resp.status_code == 422
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_create_change_rejects_unknown_field(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        rq = _make_requirement(client, pid)
        resp = client.post(
            f"/api/v1/projects/{pid}/changes",
            json={
                "title": "x",
                "change_type": "requirement_modify",
                "target_requirement_id": rq["id"],
                "changes": [{"field": "id", "new_value": "hack"}],
            },
        )
        assert resp.status_code == 422
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_impact_analysis_lists_components_and_counts(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        rq = _make_requirement(client, pid)
        client.post(
            f"/api/v1/projects/{pid}/components",
            json={
                "name": "网关组件",
                "type": "backend",
                "related_requirement_ids": [rq["id"]],
            },
        )
        cr = client.post(
            f"/api/v1/projects/{pid}/changes",
            json={
                "title": "改需求",
                "change_type": "requirement_modify",
                "target_requirement_id": rq["id"],
                "changes": [{"field": "title", "new_value": "新标题"}],
            },
        ).json()
        impact = cr["impact"]
        assert impact["components"][0]["name"] == "网关组件"
        assert impact["components"][0]["type"] == "backend"
        assert impact["documents_count"] == 0
        assert "关联组件 1 个" in impact["summary"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_approve_applies_changes_and_snapshots_version(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        rq = _make_requirement(client, pid)
        cr = client.post(
            f"/api/v1/projects/{pid}/changes",
            json={
                "title": "改为 P0",
                "change_type": "priority_change",
                "target_requirement_id": rq["id"],
                "changes": [{"field": "priority", "new_value": "P0"}],
            },
        ).json()

        resp = client.post(f"/api/v1/projects/{pid}/changes/{cr['id']}/approve")
        assert resp.status_code == 200
        assert resp.json()["status"] == "approved"

        # requirement updated
        req = client.get(f"/api/v1/projects/{pid}/requirements/{rq['id']}").json()
        assert req["priority"] == "P0"

        # version snapshot written
        versions = client.get(
            f"/api/v1/projects/{pid}/requirements/{rq['id']}/versions"
        ).json()
        assert len(versions) == 1
        v = versions[0]
        assert v["version"] == 1
        assert v["priority"] == "P0"
        assert v["change_request_id"] == cr["id"]
        assert v["code"] == "RQ-001"

        # double approve rejected
        resp2 = client.post(f"/api/v1/projects/{pid}/changes/{cr['id']}/approve")
        assert resp2.status_code == 409
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_approve_validates_enum_values(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        rq = _make_requirement(client, pid)
        cr = client.post(
            f"/api/v1/projects/{pid}/changes",
            json={
                "title": "非法优先级",
                "change_type": "priority_change",
                "target_requirement_id": rq["id"],
                "changes": [{"field": "priority", "new_value": "P9"}],
            },
        ).json()
        resp = client.post(f"/api/v1/projects/{pid}/changes/{cr['id']}/approve")
        assert resp.status_code == 422
        # still proposed after failed apply
        assert (
            client.get(f"/api/v1/projects/{pid}/changes/{cr['id']}").json()["status"]
            == "proposed"
        )
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_reject_and_delete(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        rq = _make_requirement(client, pid)
        cr = client.post(
            f"/api/v1/projects/{pid}/changes",
            json={
                "title": "拒绝我",
                "change_type": "scope_change",
                "target_requirement_id": rq["id"],
                "changes": [{"field": "title", "new_value": "不应生效"}],
            },
        ).json()

        resp = client.post(f"/api/v1/projects/{pid}/changes/{cr['id']}/reject")
        assert resp.status_code == 200
        assert resp.json()["status"] == "rejected"

        # rejected change must not modify the requirement
        req = client.get(f"/api/v1/projects/{pid}/requirements/{rq['id']}").json()
        assert req["title"] != "不应生效"

        # reject again -> 409
        assert (
            client.post(f"/api/v1/projects/{pid}/changes/{cr['id']}/reject").status_code
            == 409
        )

        # delete
        assert (
            client.delete(f"/api/v1/projects/{pid}/changes/{cr['id']}").status_code
            == 204
        )
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_change_cross_project_404(client: TestClient) -> None:
    pid = _make_project(client)
    other = _make_project(client)
    try:
        rq = _make_requirement(client, pid)
        resp = client.post(
            f"/api/v1/projects/{other}/changes",
            json={
                "title": "跨项目",
                "change_type": "requirement_modify",
                "target_requirement_id": rq["id"],
                "changes": [],
            },
        )
        assert resp.status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid}")
        client.delete(f"/api/v1/projects/{other}")


def test_recent_versions_across_project(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        rq = _make_requirement(client, pid)
        for i, prio in enumerate(["P0", "P2"]):
            cr = client.post(
                f"/api/v1/projects/{pid}/changes",
                json={
                    "title": f"调整 {i}",
                    "change_type": "priority_change",
                    "target_requirement_id": rq["id"],
                    "changes": [{"field": "priority", "new_value": prio}],
                },
            ).json()
            client.post(f"/api/v1/projects/{pid}/changes/{cr['id']}/approve")

        versions = client.get(
            f"/api/v1/projects/{pid}/requirements/{rq['id']}/versions"
        ).json()
        assert [v["version"] for v in versions] == [2, 1]
        assert versions[0]["priority"] == "P2"

        recent = client.get(f"/api/v1/projects/{pid}/changes/versions/recent").json()
        assert len(recent) == 2
    finally:
        client.delete(f"/api/v1/projects/{pid}")

import uuid

from fastapi.testclient import TestClient


def _unique_name(prefix: str = "TestProject") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def test_create_project(client: TestClient) -> None:
    name = _unique_name()
    resp = client.post(
        "/api/v1/projects",
        json={"name": name, "customer": "Acme", "industry": "Retail"},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == name
    assert body["customer"] == "Acme"
    assert body["industry"] == "Retail"
    assert body["stage"] == "discovery"
    assert body["status"] == "active"
    assert body["id"]

    # cleanup
    client.delete(f"/api/v1/projects/{body['id']}")


def test_create_project_validation(client: TestClient) -> None:
    resp = client.post("/api/v1/projects", json={"name": ""})
    assert resp.status_code == 422


def test_list_projects_sorted_by_updated(client: TestClient) -> None:
    first = client.post("/api/v1/projects", json={"name": _unique_name("First")}).json()
    second = client.post("/api/v1/projects", json={"name": _unique_name("Second")}).json()
    try:
        resp = client.get("/api/v1/projects")
        assert resp.status_code == 200
        names = [p["name"] for p in resp.json()]
        # Most recently updated first.
        assert names.index(second["name"]) < names.index(first["name"])
    finally:
        client.delete(f"/api/v1/projects/{first['id']}")
        client.delete(f"/api/v1/projects/{second['id']}")


def test_get_project(client: TestClient) -> None:
    created = client.post("/api/v1/projects", json={"name": _unique_name()}).json()
    try:
        resp = client.get(f"/api/v1/projects/{created['id']}")
        assert resp.status_code == 200
        assert resp.json()["id"] == created["id"]
    finally:
        client.delete(f"/api/v1/projects/{created['id']}")


def test_get_project_not_found(client: TestClient) -> None:
    resp = client.get(f"/api/v1/projects/{uuid.uuid4()}")
    assert resp.status_code == 404


def test_update_project_partial(client: TestClient) -> None:
    created = client.post(
        "/api/v1/projects",
        json={"name": _unique_name(), "customer": "Old", "stage": "discovery"},
    ).json()
    try:
        # Partial update: only stage changes; customer must be preserved.
        resp = client.put(
            f"/api/v1/projects/{created['id']}", json={"stage": "solution"}
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["stage"] == "solution"
        assert body["customer"] == "Old"

        # Full-field update.
        resp = client.put(
            f"/api/v1/projects/{created['id']}",
            json={"name": "Renamed", "customer": "NewCo", "stage": "review"},
        )
        body = resp.json()
        assert body["name"] == "Renamed"
        assert body["customer"] == "NewCo"
        assert body["stage"] == "review"
    finally:
        client.delete(f"/api/v1/projects/{created['id']}")


def test_archive_project(client: TestClient) -> None:
    created = client.post("/api/v1/projects", json={"name": _unique_name()}).json()
    try:
        resp = client.put(
            f"/api/v1/projects/{created['id']}", json={"status": "archived"}
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "archived"
    finally:
        client.delete(f"/api/v1/projects/{created['id']}")


def test_delete_project(client: TestClient) -> None:
    created = client.post("/api/v1/projects", json={"name": _unique_name()}).json()
    resp = client.delete(f"/api/v1/projects/{created['id']}")
    assert resp.status_code == 204
    resp = client.get(f"/api/v1/projects/{created['id']}")
    assert resp.status_code == 404

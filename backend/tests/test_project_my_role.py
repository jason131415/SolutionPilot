"""Sprint 35A — ProjectRead.my_role serialization tests.

Verifies that the caller's effective role is stamped on every ProjectRead
returned by the API, across all five roles (superuser / owner / editor /
viewer / outsider) and all four endpoints that return ProjectRead
(POST create / GET list / GET detail / PUT update).

Uses real JWT (no dependency overrides) per §5.17.
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.services import auth as auth_service

pytestmark = pytest.mark.usefixtures("test_user")

API = "/api/v1"


@pytest.fixture()
def anon_client() -> TestClient:
    return TestClient(app)


def _unique_email() -> str:
    return f"myrole-{uuid.uuid4().hex[:10]}@sptest.dev"


def _register(client: TestClient, org_name: str | None = None) -> dict:
    email = _unique_email()
    resp = client.post(
        f"{API}/auth/register",
        json={
            "email": email,
            "password": "StrongPass!123",
            "display_name": "MyRole Tester",
            "organization_name": org_name or f"MyRole Org {uuid.uuid4().hex[:6]}",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    body["email"] = email
    return body


def _headers(tokens: dict) -> dict:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def _create_project(client: TestClient, tokens: dict, name: str) -> dict:
    resp = client.post(
        f"{API}/projects",
        json={"name": name, "customer": "Customer", "industry": "IT"},
        headers=_headers(tokens),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _make_superuser(email: str) -> None:
    db = SessionLocal()
    try:
        user = auth_service.get_user_by_email(db, email)
        assert user is not None
        user.is_superuser = True
        db.commit()
    finally:
        db.close()


# ---- POST /projects: creator is always owner --------------------------------

def test_create_project_stamps_owner(anon_client: TestClient):
    tokens = _register(anon_client)
    proj = _create_project(anon_client, tokens, f"Create {uuid.uuid4().hex[:6]}")
    assert proj["my_role"] == "owner"


# ---- GET /projects/{id}: five roles -----------------------------------------

def test_get_project_owner_role(anon_client: TestClient):
    tokens = _register(anon_client)
    proj = _create_project(anon_client, tokens, f"Owner {uuid.uuid4().hex[:6]}")
    resp = anon_client.get(f"{API}/projects/{proj['id']}", headers=_headers(tokens))
    assert resp.status_code == 200
    assert resp.json()["my_role"] == "owner"


def test_get_project_editor_role(anon_client: TestClient):
    owner = _register(anon_client)
    editor = _register(anon_client)
    proj = _create_project(anon_client, owner, f"Editor {uuid.uuid4().hex[:6]}")
    # add editor as member
    editor_email = editor["email"]
    resp = anon_client.post(
        f"{API}/projects/{proj['id']}/members",
        json={"email": editor_email, "role": "editor"},
        headers=_headers(owner),
    )
    assert resp.status_code == 201, resp.text
    # editor fetches
    resp = anon_client.get(f"{API}/projects/{proj['id']}", headers=_headers(editor))
    assert resp.status_code == 200
    assert resp.json()["my_role"] == "editor"


def test_get_project_viewer_role(anon_client: TestClient):
    owner = _register(anon_client)
    viewer = _register(anon_client)
    proj = _create_project(anon_client, owner, f"Viewer {uuid.uuid4().hex[:6]}")
    anon_client.post(
        f"{API}/projects/{proj['id']}/members",
        json={"email": viewer["email"], "role": "viewer"},
        headers=_headers(owner),
    )
    resp = anon_client.get(f"{API}/projects/{proj['id']}", headers=_headers(viewer))
    assert resp.status_code == 200
    assert resp.json()["my_role"] == "viewer"


def test_get_project_outsider_404(anon_client: TestClient):
    owner = _register(anon_client)
    outsider = _register(anon_client)
    proj = _create_project(anon_client, owner, f"Outsider {uuid.uuid4().hex[:6]}")
    resp = anon_client.get(f"{API}/projects/{proj['id']}", headers=_headers(outsider))
    assert resp.status_code == 404


def test_get_project_superuser_role(anon_client: TestClient):
    owner = _register(anon_client)
    su = _register(anon_client)
    _make_superuser(su["email"])
    proj = _create_project(anon_client, owner, f"Super {uuid.uuid4().hex[:6]}")
    resp = anon_client.get(f"{API}/projects/{proj['id']}", headers=_headers(su))
    assert resp.status_code == 200
    assert resp.json()["my_role"] == "superuser"


# ---- GET /projects (list): my_role present on every row --------------------

def test_list_projects_stamps_role(anon_client: TestClient):
    owner = _register(anon_client)
    proj = _create_project(anon_client, owner, f"List {uuid.uuid4().hex[:6]}")
    resp = anon_client.get(f"{API}/projects", headers=_headers(owner))
    assert resp.status_code == 200
    rows = [r for r in resp.json() if r["id"] == proj["id"]]
    assert len(rows) == 1
    assert rows[0]["my_role"] == "owner"


def test_list_projects_viewer_sees_viewer(anon_client: TestClient):
    owner = _register(anon_client)
    viewer = _register(anon_client)
    proj = _create_project(anon_client, owner, f"ListV {uuid.uuid4().hex[:6]}")
    anon_client.post(
        f"{API}/projects/{proj['id']}/members",
        json={"email": viewer["email"], "role": "viewer"},
        headers=_headers(owner),
    )
    resp = anon_client.get(f"{API}/projects", headers=_headers(viewer))
    assert resp.status_code == 200
    rows = [r for r in resp.json() if r["id"] == proj["id"]]
    assert len(rows) == 1
    assert rows[0]["my_role"] == "viewer"


# ---- PUT /projects/{id}: returns updated my_role -----------------------------

def test_update_project_returns_editor_role(anon_client: TestClient):
    owner = _register(anon_client)
    editor = _register(anon_client)
    proj = _create_project(anon_client, owner, f"Put {uuid.uuid4().hex[:6]}")
    anon_client.post(
        f"{API}/projects/{proj['id']}/members",
        json={"email": editor["email"], "role": "editor"},
        headers=_headers(owner),
    )
    resp = anon_client.put(
        f"{API}/projects/{proj['id']}",
        json={"name": proj["name"] + " v2"},
        headers=_headers(editor),
    )
    assert resp.status_code == 200
    assert resp.json()["my_role"] == "editor"


# ---- my_role is server-derived, not client-controllable ---------------------

def test_my_role_not_client_controllable(anon_client: TestClient):
    owner = _register(anon_client)
    viewer = _register(anon_client)
    proj = _create_project(anon_client, owner, f"Forg {uuid.uuid4().hex[:6]}")
    anon_client.post(
        f"{API}/projects/{proj['id']}/members",
        json={"email": viewer["email"], "role": "viewer"},
        headers=_headers(owner),
    )
    # try to forge via query param
    resp = anon_client.get(
        f"{API}/projects/{proj['id']}?my_role=owner",
        headers=_headers(viewer),
    )
    assert resp.status_code == 200
    assert resp.json()["my_role"] == "viewer"

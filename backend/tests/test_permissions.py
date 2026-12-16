"""Sprint 22 — authorization & data isolation tests (real JWT + real deps).

These tests exercise the actual get_current_user / get_accessible_project /
visible_project_ids path with real tokens (no dependency overrides), so each
user is registered through the auth API and acts as its own account.

Acceptance mapping (方案 §13, Sprint 22):
  - A cannot see B's project: list / detail / dashboard / llm-usage all isolated
  - non-member -> 404, viewer write -> 403
  - owner member management + delete; org admin sees org projects; superuser all
  - member API semantics (add by email / patch role / remove / owner guarded)
"""
import os
import uuid

import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.models.agent_run import AgentRun
from app.models.organization_member import OrganizationMember
from app.services import auth as auth_service

pytestmark = pytest.mark.usefixtures("test_user")  # ensure users table seeded

API = "/api/v1"

# 测试超管账号凭据：口令由 conftest 注入环境变量（不再硬编码明文）
SUPER_EMAIL = "pytest@solutionpilot.local"
SUPER_PASSWORD = os.environ["SP_TEST_PASSWORD"]


@pytest.fixture()
def anon_client() -> TestClient:
    return TestClient(app)


def _unique_email() -> str:
    # .local/.test are reserved TLDs rejected by EmailStr (RFC 6761)
    return f"perm-{uuid.uuid4().hex[:10]}@sptest.dev"


def _register(client: TestClient, org_name: str | None = None) -> dict:
    email = _unique_email()
    resp = client.post(
        f"{API}/auth/register",
        json={
            "email": email,
            "password": "StrongPass!123",
            "display_name": "Permission Tester",
            "organization_name": org_name or f"Perm Org {uuid.uuid4().hex[:6]}",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    body["email"] = email  # register returns only the token pair
    return body


def _user_id(email: str) -> str:
    db = SessionLocal()
    try:
        user = auth_service.get_user_by_email(db, email)
        assert user is not None
        return user.id
    finally:
        db.close()


def _headers(tokens: dict) -> dict:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def _create_project(client: TestClient, tokens: dict, name: str) -> dict:
    resp = client.post(
        f"{API}/projects",
        json={"name": name, "customer": "Perm Customer", "industry": "IT"},
        headers=_headers(tokens),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


# ---- basic isolation --------------------------------------------------------


def test_non_member_gets_404_not_403(anon_client: TestClient) -> None:
    a = _register(anon_client)
    b = _register(anon_client)
    project = _create_project(anon_client, a, "P-A-404")

    # B cannot read the project and the API must not reveal it exists
    resp = anon_client.get(f"{API}/projects/{project['id']}", headers=_headers(b))
    assert resp.status_code == 404
    # nor modify, delete, or manage members
    resp = anon_client.put(
        f"{API}/projects/{project['id']}", json={"name": "hack"}, headers=_headers(b)
    )
    assert resp.status_code == 404
    resp = anon_client.delete(f"{API}/projects/{project['id']}", headers=_headers(b))
    assert resp.status_code == 404
    resp = anon_client.post(
        f"{API}/projects/{project['id']}/members",
        json={"email": b["email"], "role": "viewer"},
        headers=_headers(b),
    )
    assert resp.status_code == 404


def test_list_projects_isolation(anon_client: TestClient) -> None:
    a = _register(anon_client)
    b = _register(anon_client)
    project = _create_project(anon_client, a, "P-A-list")

    resp_a = anon_client.get(f"{API}/projects", headers=_headers(a))
    assert resp_a.status_code == 200
    assert project["id"] in [p["id"] for p in resp_a.json()]

    resp_b = anon_client.get(f"{API}/projects", headers=_headers(b))
    assert resp_b.status_code == 200
    assert project["id"] not in [p["id"] for p in resp_b.json()]


def test_project_creation_records_ownership(anon_client: TestClient) -> None:
    a = _register(anon_client)
    project = _create_project(anon_client, a, "P-A-owner")
    assert project["owner_id"] is not None
    assert project["org_id"] is not None


def test_superuser_sees_all_projects(anon_client: TestClient) -> None:
    a = _register(anon_client)
    b = _register(anon_client)
    pa = _create_project(anon_client, a, "P-super-A")
    pb = _create_project(anon_client, b, "P-super-B")

    login = anon_client.post(
        f"{API}/auth/login",
        json={"email": SUPER_EMAIL, "password": SUPER_PASSWORD},
    )
    assert login.status_code == 200, login.text
    super_tokens = login.json()

    resp = anon_client.get(f"{API}/projects", headers=_headers(super_tokens))
    ids = [p["id"] for p in resp.json()]
    assert pa["id"] in ids and pb["id"] in ids


# ---- roles: viewer / editor -------------------------------------------------


def test_viewer_read_only_then_editor_can_write(anon_client: TestClient) -> None:
    a = _register(anon_client)
    b = _register(anon_client)
    project = _create_project(anon_client, a, "P-A-roles")

    # owner adds B as viewer
    resp = anon_client.post(
        f"{API}/projects/{project['id']}/members",
        json={"email": b["email"], "role": "viewer"},
        headers=_headers(a),
    )
    assert resp.status_code == 201, resp.text

    # viewer can read…
    resp = anon_client.get(f"{API}/projects/{project['id']}", headers=_headers(b))
    assert resp.status_code == 200
    # …but not write
    resp = anon_client.put(
        f"{API}/projects/{project['id']}", json={"name": "hacked"}, headers=_headers(b)
    )
    assert resp.status_code == 403
    # …and cannot run agents / manage members / delete
    resp = anon_client.post(
        f"{API}/projects/{project['id']}/agents/requirement/run", headers=_headers(b)
    )
    assert resp.status_code == 403
    resp = anon_client.delete(
        f"{API}/projects/{project['id']}/members/{_user_id(b['email'])}",
        headers=_headers(b),
    )
    assert resp.status_code == 403
    resp = anon_client.delete(f"{API}/projects/{project['id']}", headers=_headers(b))
    assert resp.status_code == 403

    # owner promotes B to editor -> can write
    resp = anon_client.patch(
        f"{API}/projects/{project['id']}/members/{_user_id(b['email'])}",
        json={"role": "editor"},
        headers=_headers(a),
    )
    assert resp.status_code == 200, resp.text
    resp = anon_client.put(
        f"{API}/projects/{project['id']}", json={"name": "P-A-roles-v2"}, headers=_headers(b)
    )
    assert resp.status_code == 200, resp.text
    # editor still cannot manage members or delete
    resp = anon_client.delete(f"{API}/projects/{project['id']}", headers=_headers(b))
    assert resp.status_code == 403


def test_owner_can_delete_project(anon_client: TestClient) -> None:
    a = _register(anon_client)
    project = _create_project(anon_client, a, "P-A-delete")
    resp = anon_client.delete(f"{API}/projects/{project['id']}", headers=_headers(a))
    assert resp.status_code == 204
    resp = anon_client.get(f"{API}/projects/{project['id']}", headers=_headers(a))
    assert resp.status_code == 404


# ---- member management semantics --------------------------------------------


def test_add_member_unknown_user_404_and_duplicate_409(anon_client: TestClient) -> None:
    a = _register(anon_client)
    b = _register(anon_client)
    project = _create_project(anon_client, a, "P-A-members")

    resp = anon_client.post(
        f"{API}/projects/{project['id']}/members",
        json={"email": "nobody@nowhere.dev", "role": "viewer"},
        headers=_headers(a),
    )
    assert resp.status_code == 404

    for _ in range(2):
        resp = anon_client.post(
            f"{API}/projects/{project['id']}/members",
            json={"email": b["email"], "role": "viewer"},
            headers=_headers(a),
        )
    assert resp.status_code == 409


def test_member_role_owner_promotion_is_downgraded(anon_client: TestClient) -> None:
    a = _register(anon_client)
    b = _register(anon_client)
    project = _create_project(anon_client, a, "P-A-owner-role")

    resp = anon_client.post(
        f"{API}/projects/{project['id']}/members",
        json={"email": b["email"], "role": "owner"},
        headers=_headers(a),
    )
    assert resp.status_code == 201
    assert resp.json()["role"] == "editor"  # projects.owner_id stays authoritative

    # workbuddy P3-1: PATCH must behave identically to POST (owner -> editor)
    patch = anon_client.patch(
        f"{API}/projects/{project['id']}/members/{_user_id(b['email'])}",
        json={"role": "owner"},
        headers=_headers(a),
    )
    assert patch.status_code == 200
    assert patch.json()["role"] == "editor"


def test_owner_role_cannot_be_changed_or_removed(anon_client: TestClient) -> None:
    a = _register(anon_client)
    project = _create_project(anon_client, a, "P-A-owner-guard")

    # the project owner is not a member row: patching them yields 404
    resp = anon_client.patch(
        f"{API}/projects/{project['id']}/members/{_user_id(a['email'])}",
        json={"role": "viewer"},
        headers=_headers(a),
    )
    assert resp.status_code == 404


def test_member_crud_roundtrip(anon_client: TestClient) -> None:
    a = _register(anon_client)
    b = _register(anon_client)
    project = _create_project(anon_client, a, "P-A-crud")

    # add -> list shows the member
    anon_client.post(
        f"{API}/projects/{project['id']}/members",
        json={"email": b["email"], "role": "viewer"},
        headers=_headers(a),
    )
    members = anon_client.get(
        f"{API}/projects/{project['id']}/members", headers=_headers(a)
    )
    assert members.status_code == 200
    assert _user_id(b["email"]) in [m["user_id"] for m in members.json()]

    # promote -> remove
    anon_client.patch(
        f"{API}/projects/{project['id']}/members/{_user_id(b['email'])}",
        json={"role": "editor"},
        headers=_headers(a),
    )
    resp = anon_client.delete(
        f"{API}/projects/{project['id']}/members/{_user_id(b['email'])}",
        headers=_headers(a),
    )
    assert resp.status_code == 204

    # removed member loses access (404 again)
    resp = anon_client.get(f"{API}/projects/{project['id']}", headers=_headers(b))
    assert resp.status_code == 404


# ---- org admin & dashboard / analytics isolation -----------------------------


def test_org_admin_sees_org_projects(anon_client: TestClient) -> None:
    a = _register(anon_client)
    admin2 = _register(anon_client)
    project = _create_project(anon_client, a, "P-orgadmin")

    # make admin2 an admin of A's org (same org, not project owner/member)
    db = SessionLocal()
    try:
        org_id = db.scalar(
            __import__("sqlalchemy", fromlist=["select"])
            .select(OrganizationMember.org_id)
            .where(OrganizationMember.user_id == _user_id(a["email"]))
            .limit(1)
        )
        db.add(
            OrganizationMember(
                org_id=org_id, user_id=_user_id(admin2["email"]), role="admin"
            )
        )
        db.commit()
    finally:
        db.close()

    resp = anon_client.get(f"{API}/projects/{project['id']}", headers=_headers(admin2))
    assert resp.status_code == 200
    # org admin can manage the project (member list)
    resp = anon_client.post(
        f"{API}/projects/{project['id']}/members",
        json={"email": admin2["email"], "role": "viewer"},
        headers=_headers(admin2),
    )
    assert resp.status_code == 201


def test_dashboard_and_llm_usage_isolated(anon_client: TestClient) -> None:
    a = _register(anon_client)
    b = _register(anon_client)
    project = _create_project(anon_client, a, "P-A-usage")

    # A's project carries an agent run; B must not see its usage anywhere
    db = SessionLocal()
    try:
        db.add(
            AgentRun(
                project_id=project["id"],
                agent_name="requirement",
                task="isolation probe",
                status="success",
                tokens_in=1200,
                tokens_out=800,
                latency_ms=1500.0,
                model="test-model",
            )
        )
        db.commit()
    finally:
        db.close()

    # list: A's dashboard shows the project, B's does not
    resp_a = anon_client.get(f"{API}/dashboard/overview", headers=_headers(a))
    assert resp_a.status_code == 200
    dash_a = resp_a.json()
    assert project["id"] in [p["id"] for p in dash_a["projects"]]
    assert dash_a["stats"]["total_agent_runs"] >= 1

    resp_b = anon_client.get(f"{API}/dashboard/overview", headers=_headers(b))
    assert resp_b.status_code == 200
    dash_b = resp_b.json()
    assert project["id"] not in [p["id"] for p in dash_b["projects"]]

    # llm-usage: A sees its run; B sees zero (no visible runs)
    usage_a = anon_client.get(f"{API}/analytics/llm-usage", headers=_headers(a)).json()
    usage_b = anon_client.get(f"{API}/analytics/llm-usage", headers=_headers(b)).json()
    assert usage_a["total_runs"] >= 1
    assert usage_b["total_runs"] == 0


def test_dashboard_overview_requires_auth(anon_client: TestClient) -> None:
    assert anon_client.get(f"{API}/dashboard/overview").status_code == 401
    assert anon_client.get(f"{API}/analytics/llm-usage").status_code == 401


# ---- template isolation (workbuddy P1-1) ------------------------------------


def test_template_isolated_from_other_tenants(anon_client: TestClient) -> None:
    """Templates snapshot full solution knowledge: a stranger must not see,
    read or clone them (list / get / instantiate -> hidden or 404)."""
    a = _register(anon_client)
    c = _register(anon_client)
    project = _create_project(anon_client, a, "P-A-tpl-secret")

    anon_client.post(
        f"{API}/projects/{project['id']}/requirements",
        json={
            "title": "机密需求-勿外泄",
            "category": "functional",
            "priority": "P1",
            "description": "内部敏感信息",
            "status": "proposed",
        },
        headers=_headers(a),
    )
    tpl = anon_client.post(
        f"{API}/templates",
        json={"project_id": project["id"], "name": "Tpl-A-Secret", "industry": "FinTech"},
        headers=_headers(a),
    )
    assert tpl.status_code == 201, tpl.text
    tpl_id = tpl.json()["id"]

    # A sees its own template, with the source project id intact
    ga = anon_client.get(f"{API}/templates/{tpl_id}", headers=_headers(a))
    assert ga.status_code == 200
    assert ga.json()["source_project_id"] == project["id"]

    # C (stranger): not listed, not readable, not instantiable -> 404 all
    list_c = anon_client.get(f"{API}/templates", headers=_headers(c))
    assert tpl_id not in [t["id"] for t in list_c.json()]
    assert (
        anon_client.get(f"{API}/templates/{tpl_id}", headers=_headers(c)).status_code
        == 404
    )
    assert (
        anon_client.post(
            f"{API}/templates/{tpl_id}/instantiate",
            json={"name": "C-Clone"},
            headers=_headers(c),
        ).status_code
        == 404
    )

    # direct access to the source project is still 404 for C (no leak either way)
    assert (
        anon_client.get(f"{API}/projects/{project['id']}", headers=_headers(c)).status_code
        == 404
    )


def _seed_requirement(client: TestClient, tokens: dict, project_id: str) -> None:
    resp = client.post(
        f"{API}/projects/{project_id}/requirements",
        json={
            "title": "Seed requirement",
            "category": "functional",
            "priority": "P1",
            "description": "Seed for template snapshot",
            "status": "proposed",
        },
        headers=_headers(tokens),
    )
    assert resp.status_code == 201, resp.text


def test_template_visible_to_source_project_viewer(anon_client: TestClient) -> None:
    """Anyone with read access to the source project may also read the
    template (same knowledge boundary), keeping the source id visible."""
    a = _register(anon_client)
    b = _register(anon_client)
    project = _create_project(anon_client, a, "P-A-tpl-share")

    anon_client.post(
        f"{API}/projects/{project['id']}/members",
        json={"email": b["email"], "role": "viewer"},
        headers=_headers(a),
    )
    _seed_requirement(anon_client, a, project["id"])
    tpl = anon_client.post(
        f"{API}/templates",
        json={"project_id": project["id"], "name": "Tpl-A-Share"},
        headers=_headers(a),
    )
    assert tpl.status_code == 201, tpl.text
    tpl_id = tpl.json()["id"]

    gb = anon_client.get(f"{API}/templates/{tpl_id}", headers=_headers(b))
    assert gb.status_code == 200
    assert gb.json()["source_project_id"] == project["id"]

    # a viewer cannot create templates from a project they only read
    resp = anon_client.post(
        f"{API}/templates",
        json={"project_id": project["id"], "name": "Tpl-B-forbidden"},
        headers=_headers(b),
    )
    assert resp.status_code == 403


def test_superuser_sees_all_templates(anon_client: TestClient) -> None:
    a = _register(anon_client)
    project = _create_project(anon_client, a, "P-A-tpl-super")
    _seed_requirement(anon_client, a, project["id"])
    tpl = anon_client.post(
        f"{API}/templates",
        json={"project_id": project["id"], "name": "Tpl-A-Super"},
        headers=_headers(a),
    )
    assert tpl.status_code == 201, tpl.text
    tpl_id = tpl.json()["id"]

    login = anon_client.post(
        f"{API}/auth/login",
        json={"email": SUPER_EMAIL, "password": SUPER_PASSWORD},
    )
    super_tokens = login.json()
    resp = anon_client.get(
        f"{API}/templates/{tpl_id}", headers=_headers(super_tokens)
    )
    assert resp.status_code == 200
    assert resp.json()["source_project_id"] == project["id"]


def test_template_delete_capability_matches_authorization(anon_client: TestClient) -> None:
    """用真实 token 验证所有者、模板创建者与只读成员的提示和 DELETE 一致。"""
    owner = _register(anon_client)
    editor = _register(anon_client)
    viewer = _register(anon_client)
    project = _create_project(anon_client, owner, "UI-S2 capability")
    for tokens, role in [(editor, "editor"), (viewer, "viewer")]:
        response = anon_client.post(f"{API}/projects/{project['id']}/members", json={"email": tokens["email"], "role": role}, headers=_headers(owner))
        assert response.status_code == 201
    _seed_requirement(anon_client, owner, project["id"])
    created = anon_client.post(f"{API}/templates", json={"project_id": project["id"], "name": "Editor created template"}, headers=_headers(editor))
    assert created.status_code == 201
    template = created.json()
    assert template["can_delete"] is True
    tid = template["id"]
    for tokens, expected in [(owner, True), (editor, True), (viewer, False)]:
        for path in [f"{API}/templates", f"{API}/templates/{tid}/versions"]:
            response = anon_client.get(path, headers=_headers(tokens))
            assert response.status_code == 200
            assert next(t for t in response.json() if t["id"] == tid)["can_delete"] is expected
        assert anon_client.get(f"{API}/templates/{tid}", headers=_headers(tokens)).json()["can_delete"] is expected
    assert anon_client.delete(f"{API}/templates/{tid}", headers=_headers(viewer)).status_code == 403
    assert anon_client.delete(f"{API}/templates/{tid}", headers=_headers(owner)).status_code == 204
    assert anon_client.get(f"{API}/templates/{tid}", headers=_headers(editor)).status_code == 404

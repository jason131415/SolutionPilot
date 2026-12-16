"""Sprint 29 — user & organization management endpoint tests.

Covers the minimal closed loop:
  - User management (superuser only): list/search/detail/patch, self-lockout
    and last-superuser protections, deactivation kills live sessions.
  - Organization member management (org admin or superuser): list/add by
    registered email / role change / remove, 404/403 boundaries and the
    last-admin protection.
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_user
from app.core.database import SessionLocal
from app.models.organization import Organization
from app.models.organization_member import OrganizationMember
from app.models.user import User
from app.services import admin as admin_service
from app.services import auth as auth_service


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def org() -> Organization:
    db = SessionLocal()
    try:
        row = Organization(name=f"S29 Org {uuid.uuid4().hex[:8]}")
        db.add(row)
        db.commit()
        db.refresh(row)
        return row
    finally:
        db.close()


def _make_user(db, email: str, name: str, superuser: bool = False) -> User:
    user = User(
        email=email,
        password_hash=auth_service.hash_password("S29-password-123"),
        display_name=name,
        is_active=True,
        is_superuser=superuser,
    )
    db.add(user)
    db.flush()
    return user


@pytest.fixture()
def org_admin(org: Organization) -> User:
    db = SessionLocal()
    try:
        user = _make_user(db, f"s29admin@{org.id[:8]}.sptest.dev", "S29 Org Admin")
        db.add(OrganizationMember(org_id=org.id, user_id=user.id, role="admin"))
        db.commit()
        db.refresh(user)
        return user
    finally:
        db.close()


@pytest.fixture()
def org_member(org: Organization) -> User:
    db = SessionLocal()
    try:
        user = _make_user(db, f"s29member@{org.id[:8]}.sptest.dev", "S29 Org Member")
        db.add(OrganizationMember(org_id=org.id, user_id=user.id, role="member"))
        db.commit()
        db.refresh(user)
        return user
    finally:
        db.close()


@pytest.fixture()
def plain_user() -> User:
    db = SessionLocal()
    try:
        user = _make_user(db, f"s29plain{uuid.uuid4().hex[:8]}@sptest.dev", "S29 Plain User")
        db.commit()
        db.refresh(user)
        return user
    finally:
        db.close()


@pytest.fixture()
def client_as():
    """Factory: TestClient with get_current_user overridden to `user`."""
    clients: list[TestClient] = []

    def _make(user: User) -> TestClient:
        app = __import__("app.main", fromlist=["app"]).app
        app.dependency_overrides[get_current_user] = lambda: user
        c = TestClient(app)
        clients.append(c)
        return c

    yield _make
    for c in clients:
        c.close()
    app = __import__("app.main", fromlist=["app"]).app
    app.dependency_overrides.pop(get_current_user, None)


# ---------------------------------------------------------------------------
# user management — superuser only
# ---------------------------------------------------------------------------


def test_user_list_superuser_only(client_as, test_user, plain_user):
    client = client_as(test_user)
    r = client.get("/api/v1/admin/users")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] >= 2
    emails = {u["email"] for u in body["items"]}
    assert plain_user.email in emails


def test_user_list_search_and_pagination(client_as, test_user, plain_user):
    client = client_as(test_user)
    r = client.get("/api/v1/admin/users", params={"q": plain_user.email.split("@")[0]})
    assert r.status_code == 200
    assert r.json()["total"] == 1
    assert r.json()["items"][0]["email"] == plain_user.email

    r = client.get("/api/v1/admin/users", params={"page": 1, "page_size": 1})
    assert r.status_code == 200
    assert len(r.json()["items"]) == 1


def test_non_superuser_cannot_list_users(client_as, plain_user):
    client = client_as(plain_user)
    assert client.get("/api/v1/admin/users").status_code == 403
    assert client.get(f"/api/v1/admin/users/{plain_user.id}").status_code == 403


def test_user_detail_includes_organizations(client_as, test_user, org_admin):
    client = client_as(test_user)
    r = client.get(f"/api/v1/admin/users/{org_admin.id}")
    assert r.status_code == 200
    body = r.json()
    assert len(body["organizations"]) == 1
    assert body["organizations"][0]["role"] == "admin"


def test_patch_user_fields(client_as, test_user, plain_user):
    client = client_as(test_user)
    r = client.patch(
        f"/api/v1/admin/users/{plain_user.id}",
        json={"display_name": "Renamed", "is_superuser": True},
    )
    assert r.status_code == 200
    assert r.json()["display_name"] == "Renamed"
    assert r.json()["is_superuser"] is True

    # revert the superuser grant so later tests keep a stable superuser count
    r = client.patch(
        f"/api/v1/admin/users/{plain_user.id}", json={"is_superuser": False}
    )
    assert r.status_code == 200
    assert r.json()["is_superuser"] is False

    r = client.patch(f"/api/v1/admin/users/{plain_user.id}", json={})
    assert r.status_code == 422


def test_cannot_modify_own_account(client_as, test_user):
    client = client_as(test_user)
    r = client.patch(f"/api/v1/admin/users/{test_user.id}", json={"is_active": False})
    assert r.status_code == 422


def test_deactivated_user_loses_sessions(client_as, test_user):
    """Real-token path: after deactivation the user's access token is rejected."""
    db = SessionLocal()
    try:
        email = f"s29disable{uuid.uuid4().hex[:8]}@sptest.dev"
        user = _make_user(db, email, "S29 Disable")
        db.commit()
        db.refresh(user)
        tokens = auth_service.issue_token_pair(db, user)
    finally:
        db.close()

    client = client_as(test_user)
    r = client.patch(f"/api/v1/admin/users/{user.id}", json={"is_active": False})
    assert r.status_code == 200
    assert r.json()["is_active"] is False

    # clear the override so the real bearer path is exercised
    app = __import__("app.main", fromlist=["app"]).app
    app.dependency_overrides.pop(get_current_user, None)
    resp = TestClient(app).get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {tokens['access_token']}"}
    )
    assert resp.status_code == 401


def test_last_superuser_protection_service(test_user, plain_user):
    """Service-level guard: the last superuser cannot be demoted/deactivated."""
    from fastapi import HTTPException

    from app.schemas.admin import UserPatchRequest
    from sqlalchemy import select

    db = SessionLocal()
    # Temporarily demote every superuser except test_user so it is provably the
    # only one; restore afterwards so session-scoped state stays stable.
    other_sus = list(
        db.scalars(
            select(User).where(
                User.is_superuser.is_(True), User.id != test_user.id
            )
        ).all()
    )
    for u in other_sus:
        u.is_superuser = False
    db.commit()
    try:
        with pytest.raises(HTTPException) as exc:
            admin_service.patch_user(
                db, test_user.id, UserPatchRequest(is_active=False), plain_user
            )
        assert exc.value.status_code == 422
        with pytest.raises(HTTPException) as exc:
            admin_service.patch_user(
                db, test_user.id, UserPatchRequest(is_superuser=False), plain_user
            )
        assert exc.value.status_code == 422
    finally:
        for u in other_sus:
            u.is_superuser = True
        db.commit()
        db.close()


# ---------------------------------------------------------------------------
# organization member management
# ---------------------------------------------------------------------------


def test_org_members_boundaries(client_as, org, org_admin, org_member, plain_user):
    # org admin can list
    r = client_as(org_admin).get(f"/api/v1/admin/organizations/{org.id}/members")
    assert r.status_code == 200
    assert {m["user_id"] for m in r.json()} == {org_admin.id, org_member.id}

    # member (non-admin) gets 403
    r = client_as(org_member).get(f"/api/v1/admin/organizations/{org.id}/members")
    assert r.status_code == 403

    # outsider gets 404 (org existence hidden)
    r = client_as(plain_user).get(f"/api/v1/admin/organizations/{org.id}/members")
    assert r.status_code == 404

    # unknown org 404 for everyone
    r = client_as(org_admin).get("/api/v1/admin/organizations/nope/members")
    assert r.status_code == 404


def test_add_member_by_email(client_as, org, org_admin, plain_user):
    client = client_as(org_admin)
    r = client.post(
        f"/api/v1/admin/organizations/{org.id}/members",
        json={"email": plain_user.email, "role": "member"},
    )
    assert r.status_code == 201
    assert r.json()["email"] == plain_user.email
    assert r.json()["role"] == "member"

    # duplicate -> 409
    r = client.post(
        f"/api/v1/admin/organizations/{org.id}/members",
        json={"email": plain_user.email, "role": "member"},
    )
    assert r.status_code == 409

    # unregistered email -> 422
    r = client.post(
        f"/api/v1/admin/organizations/{org.id}/members",
        json={"email": "nobody@sptest.dev", "role": "member"},
    )
    assert r.status_code == 422

    # invalid role -> 422 (pydantic pattern)
    r = client.post(
        f"/api/v1/admin/organizations/{org.id}/members",
        json={"email": plain_user.email, "role": "superuser"},
    )
    assert r.status_code == 422


def test_role_change_and_last_admin_protection(client_as, org, org_admin, org_member):
    client = client_as(org_admin)
    # promote member to admin
    r = client.patch(
        f"/api/v1/admin/organizations/{org.id}/members/{org_member.id}",
        json={"role": "admin"},
    )
    assert r.status_code == 200
    assert r.json()["role"] == "admin"

    # now there are 2 admins: demote the original -> allowed
    r = client.patch(
        f"/api/v1/admin/organizations/{org.id}/members/{org_admin.id}",
        json={"role": "member"},
    )
    assert r.status_code == 200

    # only org_member remains admin; cannot demote it (last admin)
    client = client_as(org_member)
    r = client.patch(
        f"/api/v1/admin/organizations/{org.id}/members/{org_member.id}",
        json={"role": "member"},
    )
    assert r.status_code == 422

    # and cannot remove it
    r = client.delete(
        f"/api/v1/admin/organizations/{org.id}/members/{org_member.id}"
    )
    assert r.status_code == 422


def test_remove_member(client_as, org, org_admin, org_member, plain_user):
    client = client_as(org_admin)
    # add plain_user then remove
    client.post(
        f"/api/v1/admin/organizations/{org.id}/members",
        json={"email": plain_user.email, "role": "member"},
    )
    r = client.delete(f"/api/v1/admin/organizations/{org.id}/members/{plain_user.id}")
    assert r.status_code == 204
    # gone
    r = client.get(f"/api/v1/admin/organizations/{org.id}/members")
    assert plain_user.id not in {m["user_id"] for m in r.json()}
    # removing a non-member -> 404
    r = client.delete(f"/api/v1/admin/organizations/{org.id}/members/{plain_user.id}")
    assert r.status_code == 404


def test_superuser_manages_any_org(client_as, test_user, org, plain_user):
    client = client_as(test_user)
    r = client.get(f"/api/v1/admin/organizations/{org.id}/members")
    assert r.status_code == 200
    r = client.post(
        f"/api/v1/admin/organizations/{org.id}/members",
        json={"email": plain_user.email, "role": "admin"},
    )
    assert r.status_code == 201
    assert r.json()["role"] == "admin"


def test_org_list_superuser_only(client_as, test_user, plain_user, org, org_admin):
    client = client_as(test_user)
    r = client.get("/api/v1/admin/organizations", params={"q": "S29 Org"})
    assert r.status_code == 200
    assert any(o["id"] == org.id for o in r.json()["items"])
    assert r.json()["items"][0]["member_count"] >= 1  # org has its admin

    assert client_as(plain_user).get("/api/v1/admin/organizations").status_code == 403

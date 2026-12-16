"""Sprint 21 — authentication flow tests (real JWT/bcrypt path, no overrides).

These tests exercise the actual get_current_user dependency with real tokens,
so they use a bare TestClient (no dependency override).
"""
import threading
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import auth as auth_service

pytestmark = pytest.mark.usefixtures("test_user")  # ensure users table seeded


@pytest.fixture()
def anon_client() -> TestClient:
    return TestClient(app)


def _unique_email() -> str:
    # .local/.test etc. are reserved TLDs rejected by EmailStr (RFC 6761);
    # use a real public TLD so schema validation accepts the address.
    return f"auth-{uuid.uuid4().hex[:8]}@sptest.dev"


def _register(anon_client: TestClient, email: str | None = None) -> dict:
    email = email or _unique_email()
    resp = anon_client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "StrongPass!123",
            "display_name": "Auth Tester",
            "organization_name": "Auth Test Org",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["access_token"]
    assert body["refresh_token"]
    assert body["token_type"] == "bearer"
    assert body["expires_in"] > 0
    return body


def _auth_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ---- register --------------------------------------------------------------


def test_register_creates_user_and_org(anon_client: TestClient) -> None:
    email = _unique_email()
    _register(anon_client, email)

    # verify persisted password is hashed, not plaintext
    db = __import__("app.core.database", fromlist=["SessionLocal"]).SessionLocal()
    try:
        user = auth_service.get_user_by_email(db, email)
        assert user is not None
        assert user.password_hash != "StrongPass!123"
        assert user.password_hash.startswith("$2")  # bcrypt marker
        assert auth_service.verify_password("StrongPass!123", user.password_hash)
        assert auth_service.org_brief(db, user.id) is not None
    finally:
        db.close()


def test_register_duplicate_email_conflict(anon_client: TestClient) -> None:
    email = _unique_email()
    _register(anon_client, email)
    resp = anon_client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPass!123", "display_name": "Dup"},
    )
    assert resp.status_code == 409


def test_register_weak_password_rejected(anon_client: TestClient) -> None:
    resp = anon_client.post(
        "/api/v1/auth/register",
        json={"email": _unique_email(), "password": "short", "display_name": "Weak"},
    )
    assert resp.status_code == 422


# ---- Sprint 21 acceptance fixes (workbuddy P2-2 / P2-1) ---------------------


def test_register_whitespace_email_rejected(anon_client: TestClient) -> None:
    resp = anon_client.post(
        "/api/v1/auth/register",
        json={"email": "   ", "password": "StrongPass!123", "display_name": "Sp"},
    )
    assert resp.status_code == 422


def test_register_invalid_email_rejected(anon_client: TestClient) -> None:
    resp = anon_client.post(
        "/api/v1/auth/register",
        json={"email": "not-an-email", "password": "StrongPass!123", "display_name": "X"},
    )
    assert resp.status_code == 422


def test_register_duplicate_email_case_variant_conflict(
    anon_client: TestClient,
) -> None:
    email = _unique_email()
    _register(anon_client, email)
    resp = anon_client.post(
        "/api/v1/auth/register",
        json={
            "email": email.upper(),
            "password": "StrongPass!123",
            "display_name": "Case",
        },
    )
    assert resp.status_code == 409


def test_register_concurrent_same_email_no_500(anon_client: TestClient) -> None:
    """Race probe: concurrent registration of one email must yield exactly one
    201 and the rest 409 — never a 500 (IntegrityError must be translated)."""
    email = _unique_email()
    payload = {
        "email": email,
        "password": "StrongPass!123",
        "display_name": "Race",
    }
    results: list[int] = []
    lock = threading.Lock()

    def worker() -> None:
        c = TestClient(app)  # per-thread client, no dependency overrides
        r = c.post("/api/v1/auth/register", json=payload)
        with lock:
            results.append(r.status_code)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert results.count(201) == 1, results
    assert set(results) <= {201, 409}, results
    assert 500 not in results, results


# ---- login -----------------------------------------------------------------


def test_login_success(anon_client: TestClient) -> None:
    email = _unique_email()
    _register(anon_client, email)
    resp = anon_client.post(
        "/api/v1/auth/login", json={"email": email, "password": "StrongPass!123"}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["access_token"] and body["refresh_token"]


def test_login_wrong_password(anon_client: TestClient) -> None:
    email = _unique_email()
    _register(anon_client, email)
    resp = anon_client.post(
        "/api/v1/auth/login", json={"email": email, "password": "WrongPass!999"}
    )
    assert resp.status_code == 401


def test_login_unknown_email(anon_client: TestClient) -> None:
    resp = anon_client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@test.local", "password": "Whatever!123"},
    )
    assert resp.status_code == 401


def test_login_disabled_account(anon_client: TestClient) -> None:
    email = _unique_email()
    _register(anon_client, email)
    db = __import__("app.core.database", fromlist=["SessionLocal"]).SessionLocal()
    try:
        user = auth_service.get_user_by_email(db, email)
        user.is_active = False
        db.commit()
    finally:
        db.close()
    resp = anon_client.post(
        "/api/v1/auth/login", json={"email": email, "password": "StrongPass!123"}
    )
    # P3-5 (workbuddy): disabled accounts answer 401 with the same wording as
    # unknown emails so account state cannot be enumerated (was 403).
    assert resp.status_code == 401


# ---- refresh rotation ------------------------------------------------------


def test_refresh_rotates_and_old_token_invalid(anon_client: TestClient) -> None:
    tokens = _register(anon_client)
    resp = anon_client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert resp.status_code == 200
    new_tokens = resp.json()
    assert new_tokens["access_token"] != tokens["access_token"]
    assert new_tokens["refresh_token"] != tokens["refresh_token"]

    # old refresh token must now be invalid (rotation)
    resp2 = anon_client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert resp2.status_code == 401


def test_refresh_garbage_token(anon_client: TestClient) -> None:
    resp = anon_client.post(
        "/api/v1/auth/refresh", json={"refresh_token": "not-a-jwt"}
    )
    assert resp.status_code == 401


# ---- logout / me / protected gate ------------------------------------------


def test_logout_revokes_refresh(anon_client: TestClient) -> None:
    tokens = _register(anon_client)
    resp = anon_client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": tokens["refresh_token"]},
        headers=_auth_headers(tokens["access_token"]),
    )
    assert resp.status_code == 204
    resp2 = anon_client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert resp2.status_code == 401


def test_me_returns_user_and_org(anon_client: TestClient) -> None:
    tokens = _register(anon_client)
    resp = anon_client.get("/api/v1/auth/me", headers=_auth_headers(tokens["access_token"]))
    assert resp.status_code == 200
    body = resp.json()
    assert body["user"]["email"].endswith("@sptest.dev")
    assert body["organization"] is not None
    assert body["organization"]["role"] == "admin"


def test_me_without_token_401(anon_client: TestClient) -> None:
    assert anon_client.get("/api/v1/auth/me").status_code == 401


def test_business_api_requires_token(anon_client: TestClient) -> None:
    """Sprint 21 gate: anonymous calls to business routers are rejected."""
    assert anon_client.get("/api/v1/projects").status_code == 401
    assert anon_client.get("/api/v1/dashboard/overview").status_code == 401
    assert anon_client.post("/api/v1/projects", json={"name": "x"}).status_code == 401


def test_health_is_public(anon_client: TestClient) -> None:
    assert anon_client.get("/api/v1/health").status_code == 200


def test_garbage_access_token_401(anon_client: TestClient) -> None:
    resp = anon_client.get(
        "/api/v1/projects", headers=_auth_headers("garbage-token")
    )
    assert resp.status_code == 401

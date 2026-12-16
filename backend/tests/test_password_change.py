"""Sprint 24: password change (authenticated) + forgot-password reset flow.

change-password requires the old password, then bumps token_version (all
access tokens die) and revokes every refresh token. reset-password/request
is anti-enumeration (always 200); confirm consumes the one-time token (30 min
TTL) and does the same session-kill. All tests run through the real API on the
dedicated test DB.

Sprint 32 changed how a test *obtains* the token. It used to read
`PasswordResetToken.id` straight out of the database, because the row id **was**
the token. The plaintext is no longer stored at all — only its sha256 — so the
token now comes from the delivery sink, which is the only place it exists.
"""

import hashlib
import logging
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.database import SessionLocal
from app.main import app
from app.models.password_reset_token import PasswordResetToken
from app.models.user import User
from app.services import reset_delivery
from app.services.rate_limit import (
    _limiter_reset_all,
    password_reset_request_limit,
)

API = "/api/v1"

# Tokens the delivery sink captured, keyed by recipient. Populated by the
# autouse fixture below.
_DELIVERED: dict[str, str] = {}


@pytest.fixture(autouse=True)
def _capture_reset_delivery():
    """Intercept delivery so tests never touch SMTP or write a token file."""
    _DELIVERED.clear()
    reset_delivery.set_sink(lambda email, token: _DELIVERED.__setitem__(email, token))
    yield
    reset_delivery.set_sink(None)
    _DELIVERED.clear()


@pytest.fixture()
def pw_client() -> TestClient:
    """Bare client: no get_current_user override; auth rate-limit overrides
    from conftest stay in place (reset-request limiter bypassed) except in the
    dedicated rate-limit test."""
    return TestClient(app)


def _unique_email() -> str:
    return f"pw-{uuid.uuid4().hex[:10]}@sptest.dev"


def _register(
    client: TestClient, email: str, password: str = "StrongPass!123"
) -> dict:
    resp = client.post(
        f"{API}/auth/register",
        json={
            "email": email,
            "password": password,
            "display_name": "PW Tester",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _headers(tokens: dict) -> dict:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def _latest_reset_token(email: str) -> str:
    """The token actually delivered for `email` (Sprint 32).

    Reading it from the database is no longer possible by design — that is the
    property several tests below now assert on.
    """
    assert email in _DELIVERED, f"no reset token delivered for {email}"
    return _DELIVERED[email]


def _reset_row_id_for(email: str) -> str:
    """Id of the newest reset-token row for `email` (a detached-safe value)."""
    db = SessionLocal()
    try:
        user = db.scalar(select(User).where(User.email == email))
        assert user is not None, f"no user {email}"
        row_id = db.scalar(
            select(PasswordResetToken.id)
            .where(PasswordResetToken.user_id == user.id)
            .order_by(PasswordResetToken.created_at.desc())
            .limit(1)
        )
        assert row_id is not None, f"no reset token row for {email}"
        return row_id
    finally:
        db.close()


def _login(client: TestClient, email: str, password: str) -> int:
    return client.post(
        f"{API}/auth/login", json={"email": email, "password": password}
    ).status_code


# ---- change password --------------------------------------------------------


def test_change_password_full_flow(pw_client: TestClient) -> None:
    email = _unique_email()
    tokens = _register(pw_client, email)

    # wrong old password -> 401, nothing changes
    r = pw_client.post(
        f"{API}/auth/change-password",
        json={"old_password": "WrongPass!999", "new_password": "NewPass!123"},
        headers=_headers(tokens),
    )
    assert r.status_code == 401
    assert _login(pw_client, email, "StrongPass!123") == 200

    # weak new password -> 422
    r = pw_client.post(
        f"{API}/auth/change-password",
        json={"old_password": "StrongPass!123", "new_password": "alllowercase1"},
        headers=_headers(tokens),
    )
    assert r.status_code == 422

    # correct flow -> 204
    r = pw_client.post(
        f"{API}/auth/change-password",
        json={"old_password": "StrongPass!123", "new_password": "NewPass!123"},
        headers=_headers(tokens),
    )
    assert r.status_code == 204

    # old access token is dead (token_version bumped)
    assert pw_client.get(f"{API}/auth/me", headers=_headers(tokens)).status_code == 401
    # old refresh token is revoked
    assert (
        pw_client.post(
            f"{API}/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
        ).status_code
        == 401
    )
    # old password no longer works, new one does
    assert _login(pw_client, email, "StrongPass!123") == 401
    assert _login(pw_client, email, "NewPass!123") == 200


# ---- forgot-password reset --------------------------------------------------


def test_reset_password_full_flow(pw_client: TestClient) -> None:
    email = _unique_email()
    tokens = _register(pw_client, email)

    req = pw_client.post(
        f"{API}/auth/reset-password/request", json={"email": email}
    )
    assert req.status_code == 200

    token = _latest_reset_token(email)

    # weak new password -> 422, token NOT consumed
    r = pw_client.post(
        f"{API}/auth/reset-password/confirm",
        json={"token": token, "new_password": "short1!"},
    )
    assert r.status_code == 422

    # valid confirm -> 204
    r = pw_client.post(
        f"{API}/auth/reset-password/confirm",
        json={"token": token, "new_password": "ResetPass!123"},
    )
    assert r.status_code == 204

    # all old sessions dead
    assert pw_client.get(f"{API}/auth/me", headers=_headers(tokens)).status_code == 401
    assert (
        pw_client.post(
            f"{API}/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
        ).status_code
        == 401
    )
    assert _login(pw_client, email, "StrongPass!123") == 401
    assert _login(pw_client, email, "ResetPass!123") == 200


def test_reset_token_is_never_stored_in_plaintext(pw_client: TestClient) -> None:
    """Sprint 32 core assertion — the §9 defect, stated as a test.

    The row used to hold the token itself (`id`), so the table, any backup, and
    the log stream were all replayable into an account takeover.
    """
    email = _unique_email()
    _register(pw_client, email)
    assert (
        pw_client.post(f"{API}/auth/reset-password/request", json={"email": email})
    ).status_code == 200

    token = _latest_reset_token(email)
    db = SessionLocal()
    try:
        row = db.get(PasswordResetToken, _reset_row_id_for(email))
        assert row.id != token, "the row id must not be the token"
        assert token not in row.token_hash, "plaintext leaked into token_hash"
        assert row.token_hash == hashlib.sha256(token.encode("utf-8")).hexdigest()
    finally:
        db.close()


def test_reset_token_never_reaches_the_log(pw_client: TestClient, caplog) -> None:
    """The specific §9 defect: the token was `print()`ed on every request.

    Asserted against a very broad log level on purpose — the leak happened at
    the most verbose end, and a test that only checks WARNING would not have
    caught it.
    """
    email = _unique_email()
    _register(pw_client, email)

    with caplog.at_level(logging.DEBUG):
        assert (
            pw_client.post(f"{API}/auth/reset-password/request", json={"email": email})
        ).status_code == 200

    token = _latest_reset_token(email)
    assert token not in caplog.text, "the reset token was written to the log"


def test_reset_request_anti_enumeration(pw_client: TestClient) -> None:
    """Unknown accounts get the same 200 and no token row is created."""
    unknown_email = f"nobody-{uuid.uuid4().hex[:8]}@sptest.dev"
    req = pw_client.post(
        f"{API}/auth/reset-password/request", json={"email": unknown_email}
    )
    assert req.status_code == 200
    db = SessionLocal()
    try:
        user = db.scalar(select(User).where(User.email == unknown_email))
        assert user is None, "unknown account must not exist"
        count = db.scalar(
            select(PasswordResetToken.id).where(
                PasswordResetToken.user_id.in_(
                    select(User.id).where(User.email == unknown_email)
                )
            )
        )
        assert count is None
    finally:
        db.close()


def test_reset_token_single_use(pw_client: TestClient) -> None:
    email = _unique_email()
    _register(pw_client, email)
    pw_client.post(f"{API}/auth/reset-password/request", json={"email": email})
    token = _latest_reset_token(email)
    assert (
        pw_client.post(
            f"{API}/auth/reset-password/confirm",
            json={"token": token, "new_password": "ResetPass!123"},
        ).status_code
        == 204
    )
    # reusing the consumed token fails
    assert (
        pw_client.post(
            f"{API}/auth/reset-password/confirm",
            json={"token": token, "new_password": "AnotherPass!123"},
        ).status_code
        == 400
    )


def test_reset_token_expired(pw_client: TestClient) -> None:
    email = _unique_email()
    _register(pw_client, email)
    pw_client.post(f"{API}/auth/reset-password/request", json={"email": email})
    token = _latest_reset_token(email)
    db = SessionLocal()
    try:
        row = db.get(PasswordResetToken, _reset_row_id_for(email))
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    finally:
        db.close()
    assert (
        pw_client.post(
            f"{API}/auth/reset-password/confirm",
            json={"token": token, "new_password": "ResetPass!123"},
        ).status_code
        == 400
    )


def test_reset_request_invalidates_previous_token(pw_client: TestClient) -> None:
    email = _unique_email()
    _register(pw_client, email)
    pw_client.post(f"{API}/auth/reset-password/request", json={"email": email})
    first = _latest_reset_token(email)
    pw_client.post(f"{API}/auth/reset-password/request", json={"email": email})
    second = _latest_reset_token(email)
    assert first != second
    # the previous token is now invalid (single live token per account)
    assert (
        pw_client.post(
            f"{API}/auth/reset-password/confirm",
            json={"token": first, "new_password": "FirstPass!123"},
        ).status_code
        == 400
    )
    assert (
        pw_client.post(
            f"{API}/auth/reset-password/confirm",
            json={"token": second, "new_password": "SecondPass!123"},
        ).status_code
        == 204
    )


def test_reset_request_rate_limited(pw_client: TestClient) -> None:
    """(IP, email) x5 / min: the 6th request for the same account -> 429."""
    app.dependency_overrides.pop(password_reset_request_limit, None)
    _limiter_reset_all()
    try:
        email = f"pw-{uuid.uuid4().hex[:10]}@sptest.dev"
        codes = [
            pw_client.post(
                f"{API}/auth/reset-password/request", json={"email": email}
            ).status_code
            for _ in range(6)
        ]
        assert codes[:5] == [200] * 5, codes
        assert codes[5] == 429, codes
    finally:
        _limiter_reset_all()
        app.dependency_overrides[password_reset_request_limit] = lambda: None

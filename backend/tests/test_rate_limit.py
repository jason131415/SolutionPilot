"""Sprint 23 + workbuddy fix: auth rate limiting.

Covers the real deployment shape of the defect: the frontend proxies every
request to the backend, so `client.host` is one fixed address for all users
(the frontend container IP in docker compose). The bucket key is therefore
`(IP, email)` — distinct accounts must NEVER affect each other (P1-1), while
a single account is still throttled. Success must not consume quota (P3-1).
Register is also throttled (P2-1), refresh gets a loose per-IP quota (P3-9),
and 429 responses carry Retry-After (P3-9).

Sprint 47 (P1-9): login gets the same global runaway guard the other auth
endpoints already had, and the login dependency consumes quota atomically at
check time — the old peek-then-record split let N concurrent requests all
pass before any failure was recorded.
"""

import asyncio
import json
import time

import pytest
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient

from app.main import app
from app.services import rate_limit as rate_limit_module
from app.services.rate_limit import (
    LoginRateLimiter,
    _limiter_reset_all,
    login_rate_limit,
    refresh_rate_limit,
    register_rate_limit,
)

API = "/api/v1"
_LIMIT_DEPS = (login_rate_limit, register_rate_limit, refresh_rate_limit)


@pytest.fixture()
def real_limiter_client() -> TestClient:
    """Bare client with the real limiters enabled (pop the autouse overrides)."""
    for dep in _LIMIT_DEPS:
        app.dependency_overrides.pop(dep, None)
    _limiter_reset_all()
    yield TestClient(app)
    _limiter_reset_all()
    for dep in _LIMIT_DEPS:
        app.dependency_overrides[dep] = lambda: None


def _bad_login(client: TestClient, email: str) -> int:
    return client.post(
        f"{API}/auth/login",
        json={"email": email, "password": "WrongPass!123"},
    ).status_code


def _register(client: TestClient, email: str) -> int:
    return client.post(
        f"{API}/auth/register",
        json={"email": email, "password": "StrongPass!123"},
    ).status_code


# ---- unit: sliding window ---------------------------------------------------


def test_limiter_sliding_window() -> None:
    limiter = LoginRateLimiter(max_attempts=3, window_seconds=60)
    try:
        for _ in range(3):
            assert limiter.allow("10.0.0.9|a@x.dev") is True
        assert limiter.allow("10.0.0.9|a@x.dev") is False  # window full
        assert limiter.allow("10.0.0.10|a@x.dev") is True  # other IP unaffected
        assert limiter.allow("10.0.0.9|b@x.dev") is True  # other account unaffected
        limiter.reset("10.0.0.9|a@x.dev")
        assert limiter.allow("10.0.0.9|a@x.dev") is True
    finally:
        limiter.reset()


# ---- P1-1: distinct accounts must never share a quota -----------------------


def test_login_same_account_gets_429_after_5_failures(real_limiter_client) -> None:
    codes = [_bad_login(real_limiter_client, "rate-1@x.dev") for _ in range(6)]
    assert codes[:5] == [401] * 5, codes
    assert codes[5] == 429, codes
    # 429 carries Retry-After (P3-9)
    resp = real_limiter_client.post(
        f"{API}/auth/login",
        json={"email": "rate-1@x.dev", "password": "WrongPass!123"},
    )
    assert resp.status_code == 429
    assert resp.headers.get("retry-after") == "60"


def test_login_distinct_accounts_never_affect_each_other(real_limiter_client) -> None:
    """P1-1 core regression: 6 different accounts, one attempt each, must all
    stay 401 — no cross-account lockout even though client.host is shared
    (in production every request arrives from the same frontend container IP)."""
    codes = [_bad_login(real_limiter_client, f"rate-diff-{i}@x.dev") for i in range(6)]
    assert codes == [401] * 6, codes


def test_login_success_clears_own_bucket(real_limiter_client) -> None:
    """P3-1: a successful login proves identity and must not consume the
    quota — otherwise a few typos plus one correct login would lock the user
    out until the window rolls."""
    email = "rate-clear@x.dev"
    assert _register(real_limiter_client, email) == 201
    # 4 failures then success -> bucket cleared
    assert [_bad_login(real_limiter_client, email) for _ in range(4)] == [401] * 4
    ok = real_limiter_client.post(
        f"{API}/auth/login", json={"email": email, "password": "StrongPass!123"}
    )
    assert ok.status_code == 200
    # after the successful login the account is not locked out: failures resume
    assert _bad_login(real_limiter_client, email) == 401


# ---- P2-1: register rate limiting -------------------------------------------


def test_register_same_email_rate_limited(real_limiter_client) -> None:
    email = "rate-reg@x.dev"
    codes = [_register(real_limiter_client, email) for _ in range(4)]
    # 201 (created) / 409 (exists) both consume quota; 4th request -> 429
    assert codes[:3] == [201, 409, 409], codes
    assert codes[3] == 429, codes


def test_register_distinct_emails_not_rate_limited(real_limiter_client) -> None:
    """Different accounts must not share the register quota either (P2-1)."""
    codes = [_register(real_limiter_client, f"rate-reg-{i}@x.dev") for i in range(6)]
    assert codes == [201] * 6, codes


# ---- P3-9: refresh rate limiting ---------------------------------------------


def test_refresh_has_a_global_runaway_guard(real_limiter_client) -> None:
    """P3-9's intent survives the Sprint 32 rename, with an honest name.

    This was `test_refresh_rate_limited_per_ip`, asserting 30 then 429. The
    bucket was never per-IP — every browser is the same address behind the
    proxy — so the name promised a guarantee that did not exist. Sprint 32
    renamed it a global runaway guard and raised the ceiling to 120, because a
    *global* bucket set low is a self-inflicted denial of service: 30 requests
    from anyone would have blocked refresh for everyone.
    """
    codes = [
        real_limiter_client.post(
            f"{API}/auth/refresh", json={"refresh_token": "not-a-jwt"}
        ).status_code
        for _ in range(121)
    ]
    assert codes[:120] == [401] * 120, codes
    assert codes[120] == 429, codes


# ---- Sprint 47 (P1-9): login atomic consume + global guard -------------------


def _json_request(payload: dict) -> Request:
    """A minimal Request carrying a JSON body, for driving dependencies
    directly (Starlette reads the cached `_body`, no stream needed)."""
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/auth/login",
        "headers": [(b"content-type", b"application/json")],
        "client": ("10.9.9.9", 12345),
    }
    req = Request(scope)
    req._body = json.dumps(payload).encode()
    return req


def test_login_dependency_consumes_quota_atomically() -> None:
    """Sprint 47: the dependency itself consumes one unit under the lock.

    The old design only *peeked* here and recorded failures afterwards in the
    endpoint — so calling the dependency any number of times never raised, and
    N concurrent requests all passed before the first failure was recorded.
    Mutation anchor: reverting `allow()` back to `peek()` in
    `login_rate_limit` makes this test fail (nothing is ever consumed).
    """
    rate_limit_module._limiter_reset_all()
    try:
        request = _json_request({"email": "atomic@x.dev"})
        for _ in range(5):
            asyncio.run(login_rate_limit(request))  # consumes, never raises
        with pytest.raises(HTTPException) as excinfo:
            asyncio.run(login_rate_limit(request))
        assert excinfo.value.status_code == 429
    finally:
        rate_limit_module._limiter_reset_all()


def test_login_has_a_global_runaway_guard(real_limiter_client, monkeypatch) -> None:
    """Sprint 47: distinct-email spraying hits an overall ceiling.

    Login was the only auth endpoint without a global bucket: every fresh
    email minted a fresh (IP, email) key, so the total attempt rate was
    unbounded — and each failure on an *existing* email burns ~220ms of
    bcrypt. A small stand-in guard keeps the test fast; the wiring is what
    matters (module-level `_global_login_limiter` consulted at call time).
    """
    monkeypatch.setattr(
        rate_limit_module, "_global_login_limiter",
        LoginRateLimiter(max_attempts=3, window_seconds=60),
    )
    codes = [_bad_login(real_limiter_client, f"spray-{i}@x.dev") for i in range(4)]
    assert codes[:3] == [401] * 3, codes
    assert codes[3] == 429, "spraying distinct emails faced no global ceiling"


# ---- Sprint 32: the key table must stay bounded ------------------------------
#
# Defect: `_prune_locked` used `setdefault(key, deque())`, so *reading* an unknown
# key created it. `peek()` runs on every login attempt before the credentials are
# checked, so an unauthenticated caller looping /auth/login with a fresh random
# email added one permanent entry per request. These cases drive the data
# structure directly: reaching the same state through the API would take tens of
# thousands of requests, and the defect has nothing to do with HTTP.


def test_peek_does_not_create_keys() -> None:
    """A read-only quota check must leave no trace."""
    limiter = LoginRateLimiter(max_attempts=5, window_seconds=60)
    for i in range(500):
        assert limiter.peek(f"10.0.0.1|guess{i}@example.com") is True
    assert limiter.tracked_keys() == 0


def test_failed_attempts_are_recorded_and_reset_clears_them() -> None:
    limiter = LoginRateLimiter(max_attempts=5, window_seconds=60)
    assert limiter.allow("ip|a@example.com") is True
    assert limiter.tracked_keys() == 1
    limiter.reset("ip|a@example.com")
    assert limiter.tracked_keys() == 0


def test_touching_an_aged_out_key_deletes_it() -> None:
    """Pruning must remove the entry, not leave an empty deque behind."""
    limiter = LoginRateLimiter(max_attempts=5, window_seconds=1)
    limiter.allow("ip|once@example.com")
    assert limiter.tracked_keys() == 1

    time.sleep(1.05)
    assert limiter.peek("ip|once@example.com") is True  # full quota again
    assert limiter.tracked_keys() == 0


def test_hard_cap_holds_under_a_flood() -> None:
    """The sweep loses a race against sustained flooding; the cap must not."""
    limiter = LoginRateLimiter(max_attempts=5, window_seconds=3600, max_keys=1000)
    for i in range(20_000):
        limiter.allow(f"10.0.0.{i % 256}|flood{i}@example.com")
    assert limiter.tracked_keys() <= 1000, limiter.tracked_keys()


def test_cap_eviction_drops_the_oldest_keys_first() -> None:
    limiter = LoginRateLimiter(max_attempts=5, window_seconds=3600, max_keys=10)
    for i in range(50):
        limiter.allow(f"k{i}")
    assert limiter.tracked_keys() <= 10
    # An evicted key answers "has quota" again — that is the documented trade of
    # capping a throttle (see _enforce_cap_locked). What must hold is the bound.
    assert limiter.peek("k49") is True
    assert limiter.tracked_keys() <= 10

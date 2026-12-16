"""In-process auth rate limiting (Sprint 23 §9.2; workbuddy P1-1/P2-1/P3-1/P3-9).

Deployment note (Sprint 46 起更新): the compose stack puts nginx in front as
the only host entry point. nginx overwrites `X-Forwarded-For` with the real
`$remote_addr` and proxies `/api/*` straight to the backend, whose uvicorn
trusts the header only from the nginx peer (`--forwarded-allow-ips`). So
`request.client.host` **is** the real client IP in the container deployment,
and the `(client IP, account email)` keys below are genuinely per-client.
(Before Sprint 46 the browser reached the backend through the Next.js proxy,
every user shared the frontend container's address, and per-IP bucketing was
impossible — the global buckets were the only guards. The historical comment
is kept in git; what matters is that the global buckets below are now a
second-layer runaway guard, not the only protection.)

A successful login clears its own (IP, email) bucket (workbuddy P3-1), so
legitimate users never lock themselves out, and 429 responses carry
Retry-After (P3-9). Since Sprint 47 the login dependency *consumes* quota
atomically at check time (see `login_rate_limit`): the old peek-then-record
split let N concurrent requests all pass before any failure was recorded.

Dependency-free by design: FastAPI runs a single uvicorn worker in this
deployment, so a process-local limiter is correct. If the app is ever scaled
to multiple workers/instances, swap this for a shared store (Redis) — the
dependency signatures stay the same.
"""

from __future__ import annotations

import threading
import time
from collections import deque

from fastapi import HTTPException, Request


# Ops between opportunistic sweeps of the key table. A sweep is O(keys), so it
# must not run on every request; every few thousand keeps the steady-state table
# close to "keys seen in the last window" without measurable cost.
_SWEEP_EVERY_OPS = 1024
# Hard ceiling on tracked keys. The sweep alone loses a race against a flood
# (an attacker minting fresh keys faster than the window expires), so beyond
# this the table evicts its own oldest entries. See _enforce_cap_locked.
_DEFAULT_MAX_KEYS = 50_000


class LoginRateLimiter:
    """Sliding-window attempt counter keyed by an arbitrary string.

    Bounded by design (Sprint 32). The table used to grow forever: `_prune_locked`
    called `setdefault(key, deque())`, so *reading* an unknown key **created** it.
    `peek()` runs on every login attempt before the credentials are checked, so an
    unauthenticated caller looping `/auth/login` with a fresh random email added one
    permanent entry per request — a memory DoS reachable without an account.
    Three changes close it: reads no longer insert, a key whose hits have all
    expired is dropped, and the table has a hard cap it evicts down to.
    """

    def __init__(
        self,
        max_attempts: int = 5,
        window_seconds: int = 60,
        max_keys: int = _DEFAULT_MAX_KEYS,
    ) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._ops_since_sweep = 0

    def _live_locked(self, key: str, now: float) -> deque[float] | None:
        """Hits still inside the window for `key`, or None.

        Never inserts — that is the whole point. A key that ends up with no live
        hits is removed rather than left behind as an empty deque.
        """
        q = self._hits.get(key)
        if q is None:
            return None
        cutoff = now - self.window_seconds
        while q and q[0] <= cutoff:
            q.popleft()
        if not q:
            del self._hits[key]
            return None
        return q

    def _sweep_locked(self, now: float) -> None:
        """Drop keys with nothing live left. Expiry only — the cap is applied by
        `allow()` after each insert, so the bound holds after every call rather
        than only at the start of the next one."""
        self._ops_since_sweep += 1
        if (
            self._ops_since_sweep < _SWEEP_EVERY_OPS
            and len(self._hits) <= self.max_keys
        ):
            return
        self._ops_since_sweep = 0
        cutoff = now - self.window_seconds
        # q[-1] is the most recent hit: if even that one has aged out, every hit
        # has, so the key carries no information any more.
        for key in [k for k, q in self._hits.items() if not q or q[-1] <= cutoff]:
            del self._hits[key]

    def _enforce_cap_locked(self) -> None:
        """Evict least-recently-used keys when the table is over its ceiling.

        Evicting resets those keys' counters, i.e. it hands back quota. That is
        acceptable precisely because this limiter is a *throttle*, not an
        authorization check — and the alternative (growing without bound) turns
        a rate limiter into the very memory exhaustion it exists to discourage.
        """
        overflow = len(self._hits) - self.max_keys
        if overflow <= 0:
            return
        oldest = sorted(self._hits.items(), key=lambda kv: kv[1][-1] if kv[1] else 0.0)
        for key, _ in oldest[:overflow]:
            del self._hits[key]

    def tracked_keys(self) -> int:
        """Number of keys currently held — observability for tests and ops."""
        with self._lock:
            return len(self._hits)

    def peek(self, key: str) -> bool:
        """True when the key still has quota; does NOT record the attempt and
        does NOT create the key."""
        with self._lock:
            now = time.monotonic()
            self._sweep_locked(now)
            q = self._live_locked(key, now)
            return (len(q) if q is not None else 0) < self.max_attempts

    def allow(self, key: str) -> bool:
        """Record one attempt for the key; False when the window is full."""
        with self._lock:
            now = time.monotonic()
            self._sweep_locked(now)
            q = self._live_locked(key, now)
            if q is None:
                q = deque()
                self._hits[key] = q
            if len(q) >= self.max_attempts:
                return False
            q.append(now)
            # Applied here, not in the sweep: otherwise the table sits at
            # max_keys + 1 between the insert and the next operation's sweep.
            self._enforce_cap_locked()
            return True

    def reset(self, key: str | None = None) -> None:
        """Test hook: clear one key or the whole table."""
        with self._lock:
            if key is None:
                self._hits.clear()
            else:
                self._hits.pop(key, None)
            self._ops_since_sweep = 0


# --- per-account buckets: the real protections, keyed on (IP, email) ---------
# login: (IP, email) x5 / 60s — every attempt consumes at check time (Sprint
# 47, atomic), and a success clears the bucket so proven identity pays nothing
_login_limiter = LoginRateLimiter(max_attempts=5, window_seconds=60)
# register: (IP, email) x3 / 60s — every attempt counts (each one burns ~220ms of
# bcrypt CPU, so success must not be exempt)
_register_email_limiter = LoginRateLimiter(max_attempts=3, window_seconds=60)
# password-reset request: (IP, email) x5 / 60s — the endpoint is a mail-bomb /
# log-spam surface and must not enable email enumeration
_reset_email_limiter = LoginRateLimiter(max_attempts=5, window_seconds=60)

# --- global buckets: runaway guards, NOT per-client defences -----------------
# (Sprint 32 renamed these from `_*_ip_limiter` — the old name claimed a per-IP
# guarantee that never existed.)
#
# Historical context (pre-Sprint-46): every browser reached the backend through
# the Next.js proxy, so `request.client.host` was the frontend container for
# everyone and per-client bucketing was impossible. nginx now overwrites the
# forwarding header (see the module docstring), so these remain only as
# deliberately generous ceilings that bound runaway load. They cannot
# distinguish one client from another, which means a single caller can reach
# them and briefly throttle everyone — the trade is accepted and documented
# rather than papered over with a forged identity.
#
# Sprint 47 (P1-9): login gets a global bucket too — it was the only auth
# endpoint without one, so spraying distinct emails faced no overall ceiling
# (each failure on an *existing* email burns ~220ms of bcrypt: a CPU-DoS lever).
_global_login_limiter = LoginRateLimiter(max_attempts=120, window_seconds=60)
_global_register_limiter = LoginRateLimiter(max_attempts=120, window_seconds=60)
_global_refresh_limiter = LoginRateLimiter(max_attempts=120, window_seconds=60)
_global_reset_limiter = LoginRateLimiter(max_attempts=60, window_seconds=60)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _auth_key(request: Request, email: str) -> str:
    return f"{_client_ip(request)}|{email.strip().lower()}"


def _raise_429(detail: str) -> None:
    raise HTTPException(
        status_code=429,
        detail=detail,
        headers={"Retry-After": "60"},
    )


async def _body_email(request: Request) -> str:
    """Read the request body once (Starlette caches it, so the endpoint's own
    schema parsing can still read it afterwards)."""
    try:
        data = await request.json()
    except Exception:  # noqa: BLE001 - malformed body -> treat as no email
        return ""
    if not isinstance(data, dict):
        return ""
    value = data.get("email")
    return str(value).strip().lower() if value is not None else ""


async def login_rate_limit(request: Request) -> None:
    """Dependency: consume one unit of (IP, email) quota atomically, plus the
    global runaway guard.

    Sprint 47 (P1-9): this used to `peek()` without recording, and the endpoint
    recorded the failure *after* checking credentials. N concurrent requests
    could therefore all pass the peek before any failure was recorded — the
    real window was 5 + concurrency, about 8x the designed 5/60s at the thread
    pool's width. Consuming under the limiter lock at check time closes the
    race; `allow()` is atomic, matching the register path. The endpoint still
    clears the account bucket on a successful login (P3-1), so a proven
    identity pays nothing — including for this very attempt.
    """
    key = _auth_key(request, await _body_email(request))
    if not _login_limiter.allow(key) or not _global_login_limiter.allow("global"):
        _raise_429("Too many login attempts, please try again later")


def clear_login_bucket(request: Request, email: str) -> None:
    """Called by the login endpoint on success: a proven identity resets its
    own bucket, so a legitimate user is never locked out by earlier typos."""
    _login_limiter.reset(_auth_key(request, email))


async def register_rate_limit(request: Request) -> None:
    """Dependency: per-account bucket (IP, email) plus a global runaway guard.
    Every request consumes quota (bcrypt cost applies even to rejected emails)."""
    email = await _body_email(request)
    key = _auth_key(request, email)
    if not _register_email_limiter.allow(key) or not _global_register_limiter.allow(
        "global"
    ):
        _raise_429("Too many registration attempts, please try again later")


def refresh_rate_limit(request: Request) -> None:
    """Dependency: global runaway guard on the refresh endpoint.

    Refresh-token guessing is not what this stops — tokens are 128-bit random,
    so brute force is already infeasible; the guard exists to bound load.
    """
    if not _global_refresh_limiter.allow("global"):
        _raise_429("Too many refresh attempts, please try again later")


async def password_reset_request_limit(request: Request) -> None:
    """Dependency: per-account bucket (IP, email) plus a global runaway guard."""
    email = await _body_email(request)
    key = _auth_key(request, email)
    if not _reset_email_limiter.allow(key) or not _global_reset_limiter.allow(
        "global"
    ):
        _raise_429("Too many reset requests, please try again later")


def _limiter_reset_all() -> None:
    """Test hook: clear every limiter (used by test_rate_limit)."""
    for limiter in (
        _login_limiter,
        _global_login_limiter,
        _register_email_limiter,
        _global_register_limiter,
        _global_refresh_limiter,
        _reset_email_limiter,
        _global_reset_limiter,
    ):
        limiter.reset()

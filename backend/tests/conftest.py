import os
import secrets
import sys
from pathlib import Path

# ---- Sprint 23 / workbuddy P3-2: run tests against a dedicated database so
# the shared dev database is never polluted (was: 70->95 projects, 243->306
# users after a full run). Must be set BEFORE any app import so the engine
# binds to the test database. The test DB is created + dropped (per session)
# automatically in _prepare_test_db below.
_TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://solutionpilot:solutionpilot@localhost:5432/solutionpilot_test",
)
os.environ["DATABASE_URL"] = _TEST_DATABASE_URL
# Never let local .env LLM keys leak into offline pytest runs.
os.environ["LLM_API_KEY"] = ""
os.environ["DEEPSEEK_API_KEY"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

# Ensure the backend package is importable when tests run from backend/.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import app  # noqa: E402
from app.api.deps import get_current_user  # noqa: E402
from app.core.database import Base, SessionLocal, engine  # noqa: E402
from app.models.organization import Organization  # noqa: E402
from app.models.organization_member import OrganizationMember  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services import auth as auth_service  # noqa: E402
from app.services.rate_limit import (  # noqa: E402
    login_rate_limit,
    password_reset_request_limit,
    refresh_rate_limit,
    register_rate_limit,
)

TEST_USER_EMAIL = "pytest@solutionpilot.local"
# 口令不落库明文（2026-09-15 安全清理）：优先取环境变量（CI 已传 SP_TEST_PASSWORD），
# 未设则本次会话随机生成。conftest 建号与 test_permissions 登录共用该值——两边都从这里读，
# 不再各自硬编码，免得改一处漏一处。
TEST_USER_PASSWORD = os.environ.setdefault("SP_TEST_PASSWORD", secrets.token_urlsafe(18))


@pytest.fixture(scope="session", autouse=True)
def _prepare_test_db():
    """Create the dedicated test database + schema before the session, drop
    all tables afterwards (the empty DB itself is kept for reuse)."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    test_url = make_url(_TEST_DATABASE_URL)
    db_name = test_url.database or ""
    if not db_name.endswith("_test") or not db_name.replace("_", "").isalnum():
        raise RuntimeError("TEST_DATABASE_URL must select an isolated *_test database")
    admin_engine = create_engine(
        test_url.set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        connect_args={"connect_timeout": 10},
    )
    with admin_engine.connect() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": db_name}
        ).scalar()
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    admin_engine.dispose()

    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture(autouse=True)
def _disable_auth_rate_limits():
    """Auth rate limiting (Sprint 23) is enforced on the real endpoints; keep
    every limiter out of all existing tests via dependency override.
    test_rate_limit.py pops these locally to exercise the real limiters."""
    _LIMIT_DEPS = (
        login_rate_limit,
        register_rate_limit,
        refresh_rate_limit,
        password_reset_request_limit,
    )
    for dep in _LIMIT_DEPS:
        app.dependency_overrides[dep] = lambda: None
    yield
    for dep in _LIMIT_DEPS:
        app.dependency_overrides.pop(dep, None)


@pytest.fixture(scope="session")
def test_user(_prepare_test_db) -> User:
    """Session-scoped test user (superuser so existing business behavior is
    unaffected). Created once, reused across all test modules."""
    db = SessionLocal()
    try:
        user = auth_service.get_user_by_email(db, TEST_USER_EMAIL)
        if user is None:
            user = User(
                email=TEST_USER_EMAIL,
                password_hash=auth_service.hash_password(TEST_USER_PASSWORD),
                display_name="Pytest User",
                is_active=True,
                is_superuser=True,
            )
            db.add(user)
            db.flush()
            org = Organization(name="Pytest Org")
            db.add(org)
            db.flush()
            db.add(OrganizationMember(org_id=org.id, user_id=user.id, role="admin"))
            db.commit()
            db.refresh(user)
        return user
    finally:
        db.close()


@pytest.fixture()
def client(test_user: User) -> TestClient:
    """Business-logic client — **the entire auth layer is bypassed**.

    `get_current_user` is dependency-overridden to `test_user`, which is a
    **superuser**. So every project-scoped route resolves to SUPERUSER_ROLE:
    `get_accessible_project` never returns 404, `require_project_editor` never
    returns 403, `require_superuser` never returns 403. That is the point — it
    keeps ~30 pre-Sprint-21 business-logic files focused on what they test.

    It also means **you cannot assert anything about authentication with this
    fixture**. A 401/403/404-authz assertion here is vacuous — it passes because
    the check never runs. If you need to test auth, do what the existing suites
    do: use a bare `TestClient(app)` and register a real user through
    `/auth/register`, then send the real token.

        tests/test_permissions.py        real JWT + real deps (16 cases)
        tests/test_auth.py               login/refresh/logout
        tests/test_security_sprint23.py  token lifecycle, weak passwords
        tests/test_admin.py              own `client_as` fixture, swaps users
        tests/test_project_health.py:284 bare TestClient for the 401 case

    Route-level wiring (every project-scoped route carrying its authz
    dependency) is enforced separately and without a fixture, by
    `tests/test_route_authz_inventory.py`.
    """
    app.dependency_overrides[get_current_user] = lambda: test_user
    yield TestClient(app)
    app.dependency_overrides.pop(get_current_user, None)

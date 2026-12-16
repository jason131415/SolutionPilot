"""RC3-03 — health model split.

Semantics:
* GET /api/v1/health/live  — process liveness, NEVER touches the database,
  answers 200 even when PostgreSQL is down. Docker backend healthcheck.
* GET /api/v1/health/ready — readiness, probes PostgreSQL (SELECT 1).
  200 ready / 503 not ready. Response never leaks DB connection details.
* GET /api/v1/health      — legacy RC1 compatibility, unchanged behavior.
"""
import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.database import get_db


class _FailingSession:
    """DB-session stand-in whose probe raises like an unreachable database."""

    def execute(self, *args: object, **kwargs: object) -> None:  # noqa: ANN002, ANN003
        raise OperationalError(
            "SELECT 1",
            {},
            Exception(
                "could not connect to server: Connection refused "
                "(host=db port=5432 user=solutionpilot database=solutionpilot)"
            ),
        )


def test_liveness_returns_200_without_database(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """/health/live must answer 200 even with a dead database."""
    app = client.app
    app.dependency_overrides[get_db] = _FailingSession
    try:
        with caplog.at_level(logging.ERROR):
            resp = client.get("/api/v1/health/live")
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["version"] == "0.1.0"
    # No DB probe => no database error log from the health route.
    assert not any("[health]" in r.getMessage() for r in caplog.records)


def test_liveness_does_not_depend_on_db_dependency() -> None:
    """The liveness route must not even require the DB session dependency."""
    from app.api.routes.health import liveness

    import inspect

    sig = inspect.signature(liveness)
    assert "db" not in sig.parameters


def test_readiness_ok_when_database_up(client: TestClient) -> None:
    resp = client.get("/api/v1/health/ready")
    body = resp.json()
    if body["database"]["status"] == "down":
        pytest.skip("Database unreachable in this environment (see backend logs)")
    assert resp.status_code == 200
    assert body["status"] == "ok"
    assert body["database"] == {"status": "up"}


def test_readiness_503_when_database_down(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    app = client.app
    app.dependency_overrides[get_db] = _FailingSession
    try:
        with caplog.at_level(logging.ERROR, logger="app.api.routes.health"):
            resp = client.get("/api/v1/health/ready")
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "unavailable"
    assert body["database"] == {"status": "down"}
    # No connection detail may reach a public response (RC1 P0-05).
    assert "Connection refused" not in resp.text
    assert "host=db" not in resp.text
    assert "solutionpilot" not in resp.text
    assert "port=5432" not in resp.text
    # ...but the server-side log keeps the full detail.
    assert any("readiness probe failed" in r.message for r in caplog.records)


def test_legacy_health_unchanged(client: TestClient) -> None:
    """RC1 compatibility: /api/v1/health keeps its shape and 200 status."""
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] in {"ok", "degraded"}
    assert body["database"]["status"] in {"up", "down"}
    assert body["version"] == "0.1.0"


def test_legacy_health_stays_200_when_database_down(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """RC1 compatibility (locked): DB down => HTTP **200** with a degraded
    body. Only /health/ready reports DB unavailability as HTTP 503; the
    legacy /health endpoint must keep its original HTTP contract."""
    app = client.app
    app.dependency_overrides[get_db] = _FailingSession
    try:
        with caplog.at_level(logging.ERROR, logger="app.api.routes.health"):
            resp = client.get("/api/v1/health")
    finally:
        app.dependency_overrides.pop(get_db, None)

    # RC1 behavior: status stays 200 even though the DB probe failed.
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["database"] == {"status": "down"}
    # The public response still never leaks connection details (RC1 P0-05).
    assert "Connection refused" not in resp.text
    assert "host=db" not in resp.text
    # ...while the server-side log keeps the full exception.
    assert any("database connectivity probe failed" in r.message for r in caplog.records)

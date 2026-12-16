import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.database import get_db


def test_root_returns_service_metadata(client: TestClient) -> None:
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.json()
    assert body["service"] == "SolutionPilot API"
    assert body["version"] == "0.1.0"
    assert body["health"] == "/api/v1/health"


def test_health_endpoint_shape(client: TestClient) -> None:
    """Health must return 200 with the declared schema.

    The database may be up or down depending on the environment; the endpoint
    must never crash and must report the DB status explicitly.
    """
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] in {"ok", "degraded"}
    assert body["database"]["status"] in {"up", "down"}
    assert body["version"] == "0.1.0"


def test_health_database_connectivity(client: TestClient) -> None:
    """When PostgreSQL is reachable (dev compose), DB status must be 'up'."""
    resp = client.get("/api/v1/health")
    body = resp.json()
    if body["database"]["status"] == "down":
        # Not a test failure: report the reason instead of faking success.
        # The detail is intentionally NOT in the response (RC1 P0-05) — see
        # backend logs.
        pytest.skip("Database unreachable in this environment (see backend logs)")
    assert body["database"]["status"] == "up"
    assert body["status"] == "ok"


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


def test_health_never_leaks_database_error_detail(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """RC1 P0-05: a public endpoint must not return raw DB/driver errors.

    The client sees only status/database.status/version; the full exception
    stays in the server-side log.
    """
    app = client.app
    app.dependency_overrides[get_db] = _FailingSession
    try:
        with caplog.at_level(logging.ERROR, logger="app.api.routes.health"):
            resp = client.get("/api/v1/health")
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["database"] == {"status": "down"}
    # Raw exception text must not reach the response.
    assert "Connection refused" not in resp.text
    assert "host=db" not in resp.text
    assert "solutionpilot" not in resp.text
    # ...but the server-side log keeps the full detail.
    assert any(
        "database connectivity probe failed" in r.message for r in caplog.records
    )

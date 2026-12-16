"""RC3-01 — request correlation (X-Request-ID).

Every HTTP response carries X-Request-ID; a client-supplied id is echoed only
when it is safe (strict charset, max length, no newlines); unsafe values are
replaced with a fresh UUID; the id flows into the access log and into every
log record emitted during the request (LogRecord factory — child loggers
included, not only the access logger).

Sensitive headers (Authorization / Cookie / tokens) must never appear in logs.
"""
import logging
import re

import pytest
from fastapi.testclient import TestClient

from app.core.observability import ACCESS_LOGGER_NAME, get_request_id

_UUID_HEX = re.compile(r"^[0-9a-f]{32}$")


def test_response_always_carries_x_request_id(client: TestClient) -> None:
    for path in ("/", "/api/v1/health", "/api/v1/health/live", "/api/v1/health/ready"):
        resp = client.get(path)
        assert resp.status_code == 200
        rid = resp.headers.get("x-request-id")
        assert rid, f"{path} missing X-Request-ID"
        assert _UUID_HEX.match(rid), f"{path} id not a UUID: {rid!r}"


def test_valid_client_request_id_is_echoed(client: TestClient) -> None:
    resp = client.get("/api/v1/health/live", headers={"X-Request-ID": "client-abc_123.DE"})
    assert resp.headers["x-request-id"] == "client-abc_123.DE"


@pytest.mark.parametrize(
    "unsafe",
    [
        "bad\ninjection",  # newline — log injection
        "bad\r\ninjection",  # CRLF
        "a" * 65,  # too long
        "has space",
        "has,comma",
        "semi;colon",
        "quote\"char",
        "\\backslash",
        "",
    ],
)
def test_unsafe_client_request_id_is_replaced(client: TestClient, unsafe: str) -> None:
    resp = client.get(
        "/api/v1/health/live", headers={"X-Request-ID": unsafe} if unsafe else {}
    )
    rid = resp.headers["x-request-id"]
    assert _UUID_HEX.match(rid), f"unsafe id {unsafe!r} was not replaced: {rid!r}"


def test_request_id_traceable_across_response_and_log(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger=ACCESS_LOGGER_NAME):
        resp = client.get("/api/v1/health/live")
    rid = resp.headers["x-request-id"]
    access_records = [r for r in caplog.records if r.name == ACCESS_LOGGER_NAME]
    assert access_records, "no access-log record emitted"
    assert any(getattr(r, "request_id", None) == rid for r in access_records)


def test_exception_logger_records_carry_request_id(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """A real in-request exception record (DB probe fails on the legacy
    /health route) carries the same request_id as the response header —
    child loggers are correlated via the LogRecord factory, not just the
    access logger."""
    from sqlalchemy.exc import OperationalError

    from app.core.database import get_db

    class _FailingSession:
        def execute(self, *args: object, **kwargs: object) -> None:  # noqa: ANN002, ANN003
            raise OperationalError(
                "SELECT 1",
                {},
                Exception("could not connect to server (host=db port=5432)"),
            )

    app = client.app
    app.dependency_overrides[get_db] = _FailingSession
    try:
        with caplog.at_level(logging.ERROR, logger="app.api.routes.health"):
            resp = client.get("/api/v1/health")
    finally:
        app.dependency_overrides.pop(get_db, None)

    rid = resp.headers["x-request-id"]
    records = [r for r in caplog.records if r.name == "app.api.routes.health"]
    assert records, "expected the health route to log the failed DB probe"
    assert all(getattr(r, "request_id", None) == rid for r in records)


def test_child_logger_records_carry_request_id_in_request_context() -> None:
    """An ordinary app child logger (``app.services.*``) emits records stamped
    with the active request_id. Uses the same ContextVar the middleware sets
    for a request — the factory stamps at record creation, so no filter or
    handler propagation is involved."""
    from app.core.observability import current_request_id

    captured: list[tuple[str, str]] = []

    class _Probe(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            captured.append((record.name, getattr(record, "request_id", "<missing>")))

    probe = _Probe()
    child = logging.getLogger("app.services.plain-child")
    child.addHandler(probe)
    child.setLevel(logging.INFO)
    token = current_request_id.set("ctx-child-0001")
    try:
        child.info("ordinary child line")
    finally:
        child.removeHandler(probe)
        current_request_id.reset(token)

    assert captured == [("app.services.plain-child", "ctx-child-0001")]


def test_outside_request_request_id_is_dash() -> None:
    assert get_request_id() == "-"


def test_sensitive_headers_never_reach_logs(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """Authorization / Cookie / bearer values must not appear anywhere in the
    log stream (the request itself succeeds — the assertion is about logs)."""
    secret_auth = "Bearer rc3-secret-bearer-token-9f3a"
    secret_cookie = "session=rc3-secret-cookie-77b1"
    with caplog.at_level(logging.DEBUG):
        resp = client.get(
            "/api/v1/health/live",
            headers={"Authorization": secret_auth, "Cookie": secret_cookie},
        )
    assert resp.status_code == 200
    rendered = "\n".join(
        f"{r.name}: {r.getMessage()}" + (f" {r.exc_text}" if r.exc_text else "")
        for r in caplog.records
    )
    assert secret_auth not in rendered
    assert secret_cookie not in rendered

"""RC3-02 — structured request logging (app.access).

One access-log line per request with method / path / status_code /
duration_ms / request_id. Success is INFO; exceptions and 5xx are ERROR with
the exception type + traceback attached. No request body is ever logged.
"""
import json
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.observability import ACCESS_LOGGER_NAME, JsonFormatter, RequestContextMiddleware


def _access_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == ACCESS_LOGGER_NAME]


def test_access_log_line_has_structured_fields(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger=ACCESS_LOGGER_NAME):
        resp = client.get("/api/v1/health/live")
    assert resp.status_code == 200
    records = _access_records(caplog)
    assert records, "no access log emitted"
    record = records[-1]
    assert getattr(record, "method", None) == "GET"
    assert getattr(record, "path", None) == "/api/v1/health/live"
    assert getattr(record, "status_code", None) == 200
    assert isinstance(getattr(record, "duration_ms", None), float)
    assert getattr(record, "request_id", None) == resp.headers["x-request-id"]
    # The body must never be part of the access record.
    assert getattr(record, "body", None) is None


def test_404_is_logged_as_info(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger=ACCESS_LOGGER_NAME):
        resp = client.get("/api/v1/definitely-not-a-route")
    assert resp.status_code == 404
    record = _access_records(caplog)[-1]
    assert record.levelno == logging.INFO
    assert getattr(record, "status_code", None) == 404


def test_500_logs_error_with_exception_type(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A handler exception is captured with exc_info: the access record carries
    the exception type + traceback, and the level is ERROR."""
    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("rc3-test-boom")

    with caplog.at_level(logging.ERROR, logger=ACCESS_LOGGER_NAME):
        with TestClient(app, raise_server_exceptions=False) as test_client:
            resp = test_client.get("/boom")
    assert resp.status_code == 500
    record = _access_records(caplog)[-1]
    assert record.levelno == logging.ERROR
    assert getattr(record, "status_code", None) == 500
    assert record.exc_info is not None
    formatted = record.exc_text or ""
    assert "RuntimeError" in formatted
    assert "rc3-test-boom" in formatted


def test_request_body_never_logged(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    """A POST with a body must not surface that body in any log record."""
    payload = {"email": "rc3-log-probe@solutionpilot.local", "password": "rc3-super-secret-pw"}
    with caplog.at_level(logging.DEBUG):
        resp = client.post("/api/v1/auth/login", json=payload)
    assert resp.status_code == 401  # unknown account -> 401; the point is the logs
    rendered = "\n".join(r.getMessage() for r in caplog.records)
    assert "rc3-super-secret-pw" not in rendered
    assert "rc3-log-probe@solutionpilot.local" not in rendered


def test_json_formatter_produces_parseable_lines() -> None:
    formatter = JsonFormatter()
    record = logging.LogRecord(
        name=ACCESS_LOGGER_NAME,
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="request",
        args=(),
        exc_info=None,
    )
    for key, value in {
        "request_id": "abc123",
        "method": "GET",
        "path": "/api/v1/health",
        "status_code": 200,
        "duration_ms": 3.5,
    }.items():
        setattr(record, key, value)
    line = formatter.format(record)
    payload = json.loads(line)
    assert payload["logger"] == ACCESS_LOGGER_NAME
    assert payload["request_id"] == "abc123"
    assert payload["method"] == "GET"
    assert payload["path"] == "/api/v1/health"
    assert payload["status_code"] == 200
    assert payload["duration_ms"] == 3.5


def test_json_formatter_includes_exception() -> None:
    formatter = JsonFormatter()
    try:
        raise ValueError("rc3-json-exc")
    except ValueError:
        record = logging.LogRecord(
            name=ACCESS_LOGGER_NAME,
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="request",
            args=(),
            exc_info=logging.sys.exc_info(),
        )
    payload = json.loads(formatter.format(record))
    assert "exception" in payload
    assert "ValueError" in payload["exception"]
    assert "rc3-json-exc" in payload["exception"]

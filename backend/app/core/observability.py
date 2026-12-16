"""RC3 — request correlation + structured request logging (RC3-01 / RC3-02).

Design goals
------------
* Every HTTP request gets a `request_id` (UUID when the client does not send a
  valid one), echoed back as `X-Request-ID`, and attached to every log record
  emitted while the request is being handled (``request_id=<...>``).
* Client-supplied ``X-Request-ID`` is accepted ONLY when it is safe:
  ``[A-Za-z0-9._-]`` and at most 64 chars — no whitespace, no control
  characters, no newlines, so a hostile header can never inject into the log
  stream. Anything else is replaced with a fresh UUID.
* One structured access-log line per request (timestamp / level / logger /
  request_id / method / path / status_code / duration_ms; exception type +
  traceback on error). Request bodies, Authorization, Cookie, passwords,
  tokens, LLM prompts and uploaded content are NEVER logged.
* Production keeps Docker stdout/stderr as the single log sink (no ELK/Loki/
  Kafka). ``LOG_JSON=true`` switches root handlers to a JSON formatter so the
  same stream is machine-parseable; development keeps the readable format.
* Implemented as pure ASGI middleware (like BodySizeLimitMiddleware) rather
  than Starlette BaseHTTPMiddleware so long-lived SSE streams are not buffered.

Correlation model
-----------------
A ``ContextVar`` holds the current request id. A custom ``LogRecord`` factory
(``logging.setLogRecordFactory``) stamps ``request_id`` onto every record at
creation time, so **every** logger — root, ``app.*`` children, exception
records, pytest's ``caplog`` — carries the id. A logger-level ``Filter`` on
the root logger would NOT work here: ``Logger.handle`` only checks a logger's
*own* filters, so child-logger records never see a root filter. Outside a
request the value is ``"-"``.
"""
from __future__ import annotations

import contextvars
import json
import logging
import re
import time
import uuid
from typing import Any

# A client-supplied id is echoed only if it matches this. Deliberately strict:
# alphanumerics + dot/underscore/dash, max 64 chars. This rejects newlines,
# control characters and anything that could be interpreted as a log structure.
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

current_request_id: contextvars.ContextVar[str] = contextvars.ContextVar(
    "current_request_id", default="-"
)

ACCESS_LOGGER_NAME = "app.access"

_ACCESS_FIELDS = ("request_id", "method", "path", "status_code", "duration_ms")


def get_request_id() -> str:
    """Current request id (``"-"`` outside an HTTP request)."""
    return current_request_id.get()


def _new_request_id() -> str:
    return uuid.uuid4().hex


def _sanitize_client_request_id(raw: str | None) -> str:
    """Echo a safe client id, otherwise generate a fresh UUID.

    The header value is taken as latin-1 (HTTP headers are bytes; FastAPI
    decodes them with latin-1 semantics) and must satisfy the strict regex.
    """
    if raw and _SAFE_REQUEST_ID.match(raw):
        return raw
    return _new_request_id()


_previous_record_factory = logging.getLogRecordFactory()

_log_record_factory_installed = False


def _request_id_record_factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
    """LogRecord factory: stamp ``request_id`` at creation time.

    Runs for every ``Logger._log`` call in the process, so the id reaches
    root, child and exception records alike — regardless of handler or filter
    propagation. ``extra`` keys are applied only to attributes the record
    does not already have, so access-log ``extra={"request_id": ...}`` is
    ignored here (the ContextVar value is authoritative; the middleware
    resets the context only *after* emitting the access line).
    """
    record = _previous_record_factory(*args, **kwargs)
    record.request_id = current_request_id.get()  # type: ignore[attr-defined]
    return record


class JsonFormatter(logging.Formatter):
    """One JSON object per log line (production ``LOG_JSON=true``).

    The field set is fixed and small so the output stays parseable and does
    not silently grow with stray ``extra`` attributes. ``exc_info`` is
    rendered into an ``exception`` field as the formatted traceback so error
    context survives in JSON mode.
    """

    _FIELDS = ("timestamp", "level", "logger", "request_id", "message")

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", "-"),
            "message": record.getMessage(),
        }
        if record.name == ACCESS_LOGGER_NAME:
            for field in _ACCESS_FIELDS:
                value = getattr(record, field, None)
                if value is not None:
                    payload[field] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(*, json_logs: bool) -> None:
    """Install the request-id LogRecord factory and optionally switch to JSON.

    Called once from ``app.main``. The factory is the single correlation
    mechanism: it is process-global, idempotent, and works for every logger
    (a root-logger ``Filter`` would not propagate to child loggers).
    """
    global _log_record_factory_installed
    if not _log_record_factory_installed:
        logging.setLogRecordFactory(_request_id_record_factory)
        _log_record_factory_installed = True
    if json_logs:
        for handler in logging.getLogger().handlers:
            handler.setFormatter(JsonFormatter())


class RequestContextMiddleware:
    """Assigns/echoes ``X-Request-ID`` and logs one access line per request.

    Pure ASGI: wraps ``send`` to inject the response header and times the
    whole request. Exceptions propagate (ServerErrorMiddleware renders the
    500) but are captured here with ``exc_info`` so the access log carries the
    exception type + traceback. No request body is ever read or logged.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers") or [])
        raw_client_id = headers.get(b"x-request-id")
        request_id = _sanitize_client_request_id(
            raw_client_id.decode("latin-1") if raw_client_id else None
        )
        token = current_request_id.set(request_id)

        path = scope.get("path", "")
        method = scope.get("method", "")
        start = time.perf_counter()
        status_code = 500
        exc: BaseException | None = None

        async def send_with_header(message: dict) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message.get("status", 500)
                headers_out = list(message.get("headers", []))
                headers_out.append((b"x-request-id", request_id.encode("ascii")))
                message["headers"] = headers_out
            await send(message)

        logger = logging.getLogger(ACCESS_LOGGER_NAME)
        try:
            await self.app(scope, receive, send_with_header)
        except BaseException as caught:  # noqa: BLE001 - re-raised after logging
            exc = caught
            raise
        finally:
            duration_ms = round((time.perf_counter() - start) * 1000, 3)
            level = (
                logging.ERROR if exc is not None or status_code >= 500 else logging.INFO
            )
            # Log while the request context is still set (the LogRecord factory
            # stamps request_id from the ContextVar), then restore it. Do NOT
            # pass request_id via extra: the factory already set the attribute
            # and Python's makeRecord raises KeyError on extra keys that exist
            # on the record.
            try:
                logger.log(
                    level,
                    "request",
                    extra={
                        "method": method,
                        "path": path,
                        "status_code": status_code,
                        "duration_ms": duration_ms,
                    },
                    exc_info=exc if isinstance(exc, BaseException) else None,
                )
            finally:
                current_request_id.reset(token)

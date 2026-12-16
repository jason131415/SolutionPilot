"""Sprint 32 — request body size limit (core/body_limit.py).

The middleware is exercised in isolation with a fake ASGI app rather than
through TestClient, for two reasons: it lets the limit be set to a few bytes
instead of allocating tens of MB per case, and it makes the enforcement
mechanism visible — the distinction between the Content-Length early-out and
the streaming counter is the whole point of the design, and it is easy to
"pass" a TestClient test while only one of the two paths is exercised.
"""
from __future__ import annotations

import json

import pytest

from app.core.body_limit import BodySizeLimitMiddleware


class _Recorder:
    """Minimal ASGI app that reads the whole body, then answers 200."""

    def __init__(self) -> None:
        self.body = b""
        self.saw_disconnect = False
        self.called = False

    async def __call__(self, scope, receive, send) -> None:
        self.called = True
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                self.saw_disconnect = True
                return
            self.body += message.get("body", b"")
            if not message.get("more_body", False):
                break
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-length", b"2")],
            }
        )
        await send({"type": "http.response.body", "body": b"ok"})


def _scope(method: str = "POST", content_length: int | None = None) -> dict:
    headers = []
    if content_length is not None:
        headers.append((b"content-length", str(content_length).encode()))
    return {"type": "http", "method": method, "headers": headers, "path": "/"}


def _body_messages(body: bytes, chunk: int | None = None) -> list[dict]:
    if chunk is None or chunk >= len(body):
        return [{"type": "http.request", "body": body, "more_body": False}]
    out = []
    for start in range(0, len(body), chunk):
        piece = body[start : start + chunk]
        end = start + chunk
        out.append(
            {
                "type": "http.request",
                "body": piece,
                "more_body": end < len(body),
            }
        )
    return out


def _receive_from(messages: list[dict]):
    queue = list(messages)

    async def receive():
        if queue:
            return queue.pop(0)
        return {"type": "http.disconnect"}

    return receive


async def _run(middleware, scope, messages, collector: _Recorder) -> list[dict]:
    sent: list[dict] = []

    async def send(message):
        sent.append(message)

    await middleware(scope, _receive_from(messages), send)
    return sent


def _status(sent: list[dict]) -> int:
    for message in sent:
        if message["type"] == "http.response.start":
            return message["status"]
    raise AssertionError("no response was started")


def _detail(sent: list[dict]) -> str:
    for message in sent:
        if message["type"] == "http.response.body":
            return json.loads(message["body"])["detail"]
    return ""


# ---- layer 1: Content-Length early-out --------------------------------------


@pytest.mark.anyio
async def test_declared_oversize_is_rejected_before_the_body_is_read() -> None:
    inner = _Recorder()
    middleware = BodySizeLimitMiddleware(inner, max_bytes=1000)

    sent = await _run(
        middleware,
        _scope(content_length=99_999),
        _body_messages(b"x" * 99_999),
        inner,
    )

    assert _status(sent) == 413
    assert "limit" in _detail(sent)
    # the whole point of layer 1: the inner app never runs, so nothing is spooled
    assert inner.called is False


@pytest.mark.anyio
async def test_declared_within_limit_passes_through() -> None:
    inner = _Recorder()
    middleware = BodySizeLimitMiddleware(inner, max_bytes=1000)

    sent = await _run(
        middleware, _scope(content_length=1000), _body_messages(b"x" * 1000), inner
    )

    assert _status(sent) == 200
    assert inner.body == b"x" * 1000


# ---- layer 2: streaming counter ---------------------------------------------


@pytest.mark.anyio
async def test_streamed_body_without_content_length_is_aborted() -> None:
    """The case layer 1 cannot see: chunked bodies carry no Content-Length."""
    inner = _Recorder()
    middleware = BodySizeLimitMiddleware(inner, max_bytes=100)
    messages = _body_messages(b"x" * 500, chunk=64)

    await _run(middleware, _scope(content_length=None), messages, inner)

    assert inner.saw_disconnect is True, "the stream must be cut off mid-body"
    # The contract of layer 2 is that the body stops arriving — not that the
    # client gets a pretty 413. A response may already be in flight by the time
    # the counter trips, so _Recorder simply winds up without replying.
    assert len(inner.body) <= 100, "the limit must hold, not merely be reported"


@pytest.mark.anyio
async def test_lying_content_length_is_caught_by_the_counter() -> None:
    """A client claiming 10 bytes while sending 500 must still be stopped."""
    inner = _Recorder()
    middleware = BodySizeLimitMiddleware(inner, max_bytes=100)

    await _run(
        middleware,
        _scope(content_length=10),  # lie: under the limit
        _body_messages(b"x" * 500, chunk=64),
        inner,
    )

    assert inner.saw_disconnect is True
    assert len(inner.body) <= 100


# ---- non-bodied methods are untouched ----------------------------------------


@pytest.mark.anyio
async def test_get_is_not_wrapped() -> None:
    inner = _Recorder()
    middleware = BodySizeLimitMiddleware(inner, max_bytes=1)
    messages = [{"type": "http.request", "body": b"", "more_body": False}]

    sent = await _run(middleware, _scope(method="GET", content_length=99_999), messages, inner)

    assert _status(sent) == 200
    assert inner.called is True

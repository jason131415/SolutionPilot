"""Request body size limit (Sprint 32).

Why a middleware and not a route check
--------------------------------------
Starlette's `MultiPartParser` caps *field* size via `max_part_size`, but the
check sits in the `if self._current_part.file is None:` branch of
`on_part_data` — file parts are written to a `SpooledTemporaryFile` with **no
upper bound**. So a multi-GB upload is spooled to disk during parsing, which
happens strictly *before* the route handler and its dependencies run. A check
inside `upload_file()` therefore cannot prevent the disk fill: by the time the
handler is called the body has already been read.

This wraps the ASGI `receive` channel instead, so the abort happens while the
body is still arriving.

Two enforcement layers, deliberately asymmetric
-----------------------------------------------
1. `Content-Length` is checked first and rejected with a clean **413**. Every
   honest client — including our own frontend — sends it, so the common case
   gets a proper error body.
2. A running byte counter aborts anything that gets past layer 1. It handles
   both a lying `Content-Length` and `Transfer-Encoding: chunked`, which omits
   it entirely. Because the response may already be in flight by then, this
   layer surfaces as a connection abort rather than a 413 — a deliberate
   trade: correctness of the *limit* matters more than the shape of the error
   for a client that is already misbehaving.
"""
from __future__ import annotations

import json

# Methods whose bodies we inspect. GET/HEAD/DELETE carry none in this API, and
# skipping them avoids wrapping the receive channel needlessly.
_BODIED_METHODS = frozenset({"POST", "PUT", "PATCH"})


class BodyTooLarge(Exception):
    """Raised inside the wrapped receive channel when the cap is exceeded."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        super().__init__(f"request body exceeded {limit} bytes")


def _declared_length(scope: dict) -> int | None:
    for name, value in scope.get("headers", ()):
        if name == b"content-length":
            try:
                return int(value.decode("latin-1").strip())
            except (ValueError, UnicodeDecodeError):
                # A malformed Content-Length is not something we can trust for a
                # limit check; fall through to the streaming counter.
                return None
    return None


async def _send_413(send, limit: int) -> None:
    body = json.dumps(
        {"detail": f"Request body exceeds {limit // (1024 * 1024)} MB limit"}
    ).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
                # Tell the client not to keep streaming into a socket we have
                # already stopped reading from.
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class BodySizeLimitMiddleware:
    """Pure-ASGI middleware capping the request body at `max_bytes`."""

    def __init__(self, app, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http" or scope.get("method") not in _BODIED_METHODS:
            await self.app(scope, receive, send)
            return

        declared = _declared_length(scope)
        if declared is not None and declared > self.max_bytes:
            await _send_413(send, self.max_bytes)
            return

        received = 0

        async def limited_receive():
            nonlocal received
            if received > self.max_bytes:
                # Stop pulling from the socket. Starlette turns this into a
                # ClientDisconnect and unwinds the request.
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    return {"type": "http.disconnect"}
            return message

        await self.app(scope, limited_receive, send)

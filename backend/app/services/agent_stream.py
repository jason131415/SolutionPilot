"""SSE fan-out for streaming agent runs (Sprint 28 A5).

A daemon worker thread (own DB session) runs the streaming agent and emits
events into a queue; the async response generator drains the queue as SSE.
Client disconnect is detected two independent ways (A5 fix, D2):

1. `request.is_disconnected()` is polled on every drained event — when the
   client is gone the cancel event is set immediately;
2. a `BackgroundTask` sets the cancel event when the response truly ends.

The worker polls `is_cancelled()` and the LLM stream reader aborts upstream
generation, so a cancelled run records `aborted` and persists nothing.
"""
from __future__ import annotations

import asyncio
import json
import queue
import threading

import logging

from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from app.core.database import SessionLocal

logger = logging.getLogger(__name__)


class _Cancelled(Exception):
    pass


def sse_stream(request: Request, worker_fn) -> StreamingResponse:
    """Run `worker_fn(emit, is_cancelled)` in a daemon thread, fan out to SSE.

    worker_fn signature: (emit: callable[[dict], None], is_cancelled: callable[[], bool]) -> None
    Events are `event: <type>` + `data: <json>` frames.
    """
    events: queue.Queue = queue.Queue()
    cancel = threading.Event()

    def emit(ev: dict) -> None:
        events.put(ev)

    def is_cancelled() -> bool:
        return cancel.is_set()

    def worker() -> None:
        try:
            worker_fn(emit, is_cancelled)
        except Exception as exc:  # noqa: BLE001 — never leave the stream hanging
            try:
                # Sprint 47 (P1-12): only HTTPException detail is safe to fan
                # out (base_agent already sanitizes it); anything else (DB
                # errors, vendor bodies inside LLMError) degrades to a generic
                # message — the full stack stays in the server log.
                if isinstance(exc, HTTPException):
                    message = f"{exc.status_code}: {exc.detail}"
                else:
                    logger.exception("SSE worker failed with an internal error")
                    message = f"内部错误（{type(exc).__name__}），详情见服务端日志"
                emit({"type": "error", "message": message})
            except Exception:
                pass
        finally:
            events.put(None)

    threading.Thread(target=worker, daemon=True).start()

    async def generate():
        try:
            while True:
                ev = await asyncio.to_thread(events.get)
                if ev is None:
                    break
                # A5 fix (D2): detect disconnect on every event, not in a
                # sync-generator finally that Starlette may never run.
                if await request.is_disconnected():
                    cancel.set()
                    break
                if ev.get("type") == "delta" and not ev.get("delta"):
                    continue
                yield f"event: {ev['type']}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
        finally:
            cancel.set()  # belt-and-braces: also fire on normal end/error

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        background=BackgroundTask(cancel.set),
    )


def stream_requirement_agent(request: Request, project_id: str) -> StreamingResponse:
    from app.agents.requirement_agent import run_requirement_agent_streamed

    def _worker(emit, is_cancelled) -> None:
        db = SessionLocal()
        try:
            run_requirement_agent_streamed(db, project_id, emit, is_cancelled=is_cancelled)
        finally:
            db.close()

    return sse_stream(request, _worker)

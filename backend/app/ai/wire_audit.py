"""IC-01: proof of the bytes actually handed to the provider transport.

Why this module exists
----------------------
`AgentRun.input_context` is a *bounded convenience copy* of the text an agent
was asked about (historically ``input_context[:10000]``), and `AgentRun.output`
is likewise sliced. Neither can serve as intake evidence: they are written
before the call, are truncated independently of the prompt-fitting that
actually happens in ``BaseAgent._fit_prompt``, and are sliced again at write
time. Run 04's report leaned on ``tokens_in`` as if it proved "the whole
context reached the model" — it does not (``total_prompt`` is a sum over
continuation calls that each resend the same base messages).

This module therefore captures the payload at the single point where it becomes
wire bytes: ``LLMClient.chat``/``LLMClient.chat_stream``. Nothing between that
point and the socket can change the content.

Fidelity
--------
``serialize_wire`` reproduces the exact bytes ``httpx`` produces for
``json=payload`` (``httpx._content.encode_json`` -> ``json.dumps`` with
defaults). ``tests/test_wire_audit_fidelity.py`` asserts byte equality against
the real encoder, so an httpx upgrade that changes separators fails loudly
instead of silently making every recorded hash meaningless.

Storage
-------
Records land in ``provider_wire_audits`` whose ``wire_text`` column is an
unbounded ``Text`` — deliberately outside the AgentRun slice limits.
``wire_audit_store_text=False`` keeps only the digest; consumers that need to
re-verify membership MUST then treat intake as unproven (see
``solution_integrity_v2``), because a digest alone cannot be searched.
"""
from __future__ import annotations

import hashlib
import json
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from typing import Any


def estimate_tokens(text: str) -> int:
    """Local import shim.

    `app.agents.base_agent` imports the LLM client, which imports this module —
    importing it back at module scope is a cycle. The helper is a pure
    function, so deferring the import is safe.
    """
    from app.agents.base_agent import estimate_tokens as _estimate_tokens

    return _estimate_tokens(text)


def serialize_wire(payload: dict[str, Any]) -> str:
    """Return the exact request body string httpx will send for `json=payload`.

    Mirrors ``httpx._content.encode_json``: ``json.dumps(..., ensure_ascii=False,
    separators=(",", ":"), allow_nan=False)``. Verified byte-for-byte by
    tests/test_b2r4_ic_evidence.py::test_wire_serialization_matches_httpx_encoder,
    so an httpx upgrade that changes the recipe fails loudly instead of
    silently making every recorded hash — and every membership test — wrong.
    (``ensure_ascii=False`` also matters semantically: with escapes on, Chinese
    requirement text would not be findable in the recorded body.)
    """
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"),
                      allow_nan=False)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class WireRecord:
    """One provider request, as it left the process."""

    model: str
    wire_text: str
    wire_sha256: str
    wire_chars: int
    wire_estimate_tokens: int
    message_sha256: list[str]
    message_chars: list[int]
    message_count: int
    purpose: str = ""
    agent_name: str = ""
    task: str = ""
    project_id: str | None = None
    agent_run_id: str | None = None
    # Non-empty iff BaseAgent._fit_prompt (or an equivalent pre-transport
    # fitter) cut the assembled context. Readers MUST treat a non-empty note
    # as "the whole input did NOT reach the provider".
    truncation_note: str = ""
    stream: bool = False
    continuation_index: int = 0

    @property
    def truncated(self) -> bool:
        return bool(self.truncation_note)

    def contains(self, needle: str) -> bool:
        """Exact membership test against the bytes actually sent."""
        return needle in self.wire_text


@dataclass
class _Sink:
    records: list[WireRecord] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)


_WIRE_SINK: ContextVar[_Sink | None] = ContextVar("sp_wire_sink", default=None)


class wire_capture:
    """Context manager collecting every provider request made inside it.

    Nested/sequential use is safe: each `wire_capture` installs its own sink
    and restores the previous one on exit, so a batch runner cannot leak its
    records into an unrelated caller.
    """

    def __init__(self, *, purpose: str = "", agent_name: str = "", task: str = "",
                 project_id: str | None = None, truncation_note: str = ""):
        self._meta = {
            "purpose": purpose,
            "agent_name": agent_name,
            "task": task,
            "project_id": project_id,
            "truncation_note": truncation_note,
        }
        self._token: Token[_Sink | None] | None = None
        self._sink = _Sink()

    def __enter__(self) -> "wire_capture":
        self._sink.meta = dict(self._meta)
        self._token = _WIRE_SINK.set(self._sink)
        return self

    def __exit__(self, *exc_info) -> None:
        if self._token is not None:
            _WIRE_SINK.reset(self._token)
            self._token = None

    @property
    def records(self) -> list[WireRecord]:
        return list(self._sink.records)

    def drain(self) -> list[WireRecord]:
        out = self.records
        self._sink.records.clear()
        return out


def record_wire(payload: dict[str, Any], *, stream: bool,
                continuation_index: int = 0) -> WireRecord | None:
    """Called by LLMClient at both transport exits. No-op when no sink is open."""
    sink = _WIRE_SINK.get()
    if sink is None:
        return None
    wire_text = serialize_wire(payload)
    messages = payload.get("messages") or []
    message_sha256: list[str] = []
    message_chars: list[int] = []
    for message in messages:
        content = message.get("content") if isinstance(message, dict) else None
        text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=True)
        message_sha256.append(_sha256(text))
        message_chars.append(len(text))
    meta = sink.meta or {}
    record = WireRecord(
        model=str(payload.get("model", "")),
        wire_text=wire_text,
        wire_sha256=_sha256(wire_text),
        wire_chars=len(wire_text),
        wire_estimate_tokens=estimate_tokens(wire_text),
        message_sha256=message_sha256,
        message_chars=message_chars,
        message_count=len(messages),
        stream=stream,
        continuation_index=continuation_index,
        # Metadata comes from the capture that is currently installed: the
        # agent name / task / purpose and, critically, whether the assembled
        # context was cut before it reached the transport (IC-01).
        purpose=str(meta.get("purpose", "")),
        agent_name=str(meta.get("agent_name", "")),
        task=str(meta.get("task", "")),
        project_id=meta.get("project_id"),
        truncation_note=str(meta.get("truncation_note", "")),
    )
    sink.records.append(record)
    return record


def set_capture_meta(**kwargs: Any) -> None:
    """Update the active capture's metadata mid-flight.

    Used by BaseAgent once `_fit_prompt` has reported a truncation: the note
    must be attached to every subsequent request of that operation.
    """
    sink = _WIRE_SINK.get()
    if sink is None:
        return
    sink.meta.update(kwargs)


def current_sink_meta() -> dict[str, Any]:
    """Metadata (agent/task/purpose/truncation) known to the active capture."""
    sink = _WIRE_SINK.get()
    return dict(sink.meta) if sink is not None else {}

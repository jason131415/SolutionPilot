"""BaseAgent (spec §14: Service → Workflow → Agents → LLM Client).

Implements §17.1 LLM error handling:
- LLM call failure: retry up to 2 times.
- Schema validation failure: one repair pass (re-prompt with error message).
- Still failing: AgentRun marked failed, explicit error raised (never silent, no fake data).
When the LLM is not configured, agents return status="fallback" so callers may
use the deterministic rule engine (explicit, non-fake fallback).
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, cast

from fastapi import HTTPException
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.ai.llm_client import (
    LLMClient,
    LLMError,
    LLMJSONError,
    LLMStreamCancelled,
    get_llm_client,
)
from app.ai.wire_audit import set_capture_meta, wire_capture
from app.core.config import get_settings
from app.models.agent_run import AgentRun
from app.models.provider_wire_audit import persist_wire_records

logger = logging.getLogger(__name__)

_ASCII = re.compile(r"[\x00-\x7f]")

# Appended to a truncated user message so the model knows the input is partial.
# Without it the agent answers confidently from half the material, which is the
# "looks complete but isn't" failure §5.7 exists to prevent.
_TRUNCATION_MARKER = "\n\n[注：输入内容过长已截断，以上为前部节选。]"

# Sent when the provider cut the OUTPUT short (finish_reason="length"). Mirrors
# the document path's continuation instruction (agents/document_agent.py): same
# situation, same model, so the same wording. The instruction is explicit about
# not repeating and not adding preamble because the stitched parts are parsed as
# one JSON document.
_JSON_CONTINUATION_PROMPT = (
    "你上一条输出因长度限制被截断了。请从中断处无缝继续输出剩余 JSON："
    "不要重复已经输出的任何内容，不要输出任何前言、解释或代码块标记，"
    "直接从被截断的位置继续输出，直到整个 JSON 完整结束。"
)


def _finish_reason(result: object) -> str | None:
    """`finish_reason` off an LLM result object.

    The real `ChatResult` always carries the field. A few test doubles predate
    it, and "the double does not model it" must read as "not truncated" rather
    than crash the call path — hence getattr with a default.
    """
    return getattr(result, "finish_reason", None)


def estimate_tokens(text: str) -> int:
    """Conservative token estimate.

    No tokenizer is bundled: adding one (tiktoken) pins this to a model family,
    and the configured provider is merely OpenAI-*compatible* — its tokenizer is
    not necessarily OpenAI's. This heuristic over-counts rather than under-counts,
    which is the safe direction for a budget: ~4 ASCII characters per token, and
    one token per non-ASCII character (CJK is close to 1:1, so this is accurate
    there and pessimistic for ASCII).
    """
    if not text:
        return 0
    ascii_chars = len(_ASCII.findall(text))
    return ascii_chars // 4 + (len(text) - ascii_chars)

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"


@dataclass
class ProviderCallRecord:
    """One provider call inside one logical operation (RC4-B1 P0-1).

    Why this exists: the RC4-B1 formal rerun failed with
    ``LLMBudgetExhausted (3 calls)`` and the audit row said nothing about what
    those calls were — `tokens_in/out = 0` (the failure path never received a
    usage object), no finish_reason, no split between "output was too long",
    "schema repair", "transport retry" and "provider timeout". Choosing a fix
    from that record would be guessing, which the remediation scope forbids.

    This is the missing attribution: *why* each call was made and how it ended.
    It rides on existing surfaces only — a structured log line per call plus a
    compact summary appended to a failed AgentRun's `output` — so no schema
    migration is needed. It never records the API key, the Authorization header
    or the prompt body.
    """

    index: int
    purpose: str  # initial | continuation | retry | schema_repair
    outcome: str  # ok | error
    finish_reason: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    json_ok: bool | None = None
    error: str | None = None
    # B2-02 (P1-01): per-call model identity. `requested_model` is what this
    # product sent for this call; `actual_model` is strictly what the provider
    # returned (None on transport failure / when the provider returned no
    # model field). Together they preserve A → B across a run's calls.
    requested_model: str | None = None
    actual_model: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "call": self.index,
            "purpose": self.purpose,
            "outcome": self.outcome,
            "finish_reason": self.finish_reason,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "latency_ms": self.latency_ms,
            "json_ok": self.json_ok,
            "requested_model": self.requested_model,
            "actual_model": self.actual_model,
            "error": (self.error or "")[:200] or None,
        }


def _log_provider_call(agent: str, record: ProviderCallRecord, budget: "_CallBudget") -> None:
    """One structured line per provider call (server log, not a DB row)."""
    logger.info(
        "llm_provider_call agent=%s call=%d purpose=%s outcome=%s "
        "finish_reason=%s prompt_tokens=%d completion_tokens=%d latency_ms=%d "
        "json_ok=%s budget=%d/%d requested_model=%s actual_model=%s error=%s",
        agent, record.index, record.purpose, record.outcome, record.finish_reason,
        record.prompt_tokens, record.completion_tokens, record.latency_ms,
        record.json_ok, budget.used, budget.limit,
        record.requested_model or "-", record.actual_model or "-",
        (record.error or "")[:200] or "-",
    )


def _result_requested_model(result: object, fallback: str | None) -> str | None:
    """Requested model carried by a ChatResult, else the client's configured model.

    Test doubles that predate B2-02 do not carry `requested_model`; for them the
    request was still made with the client's configured model, so that value is
    the honest per-call fact.
    """
    return getattr(result, "requested_model", None) or fallback


def _last_observed_actual_model(trace: list[ProviderCallRecord] | None) -> str | None:
    """Last provider-returned actual model across an operation's calls.

    B2-02 (P1-01): AgentRun.actual_model is defined as the model of the LAST
    provider response that actually carried a model field. The per-call records
    in `trace` keep every intermediate value (A → B), so callers auditing a
    change in provider-returned model can see it call by call.
    """
    for record in reversed(trace or []):
        if record.actual_model is not None:
            return record.actual_model
    return None


def _summarize_trace(trace: list[ProviderCallRecord] | None) -> str:
    """Compact one-line-per-call summary for an AgentRun's `output` field."""
    if not trace:
        return ""
    return "\n[provider-calls] " + json.dumps(
        [record.to_dict() for record in trace], ensure_ascii=False
    )


class LLMBudgetExhausted(LLMError):
    """Raised when one logical operation has spent its whole LLM call budget.

    Subclasses LLMError so existing callers still treat it as an LLM failure,
    but `_call_with_retry` re-raises it *before* the generic handler — a budget
    that is already spent must not be retried into existence.
    """

    def __init__(self, message: str):
        super().__init__(message, retryable=False)


class _CallBudget:
    """Counts LLM calls made by one logical operation (§5.6: hard cap 3).

    Sprint 34. Retry counts used to multiply: `run_llm` ran its validate/repair
    cycle `max_retries + 1` (3) times, and each of those called
    `_call_with_retry`, which itself retried `max_retries + 1` (3) times. Worst
    case was therefore 3 x 3 = **9 full-price calls for a single operation** —
    reachable whenever the provider is flaky (2 transport failures then a
    success, per outer attempt) and the output keeps failing schema validation.

    The per-layer retries are still useful; what was missing was a budget that
    spans both layers. `used` is also what gets reported, so an operation that
    hit the ceiling fails loudly rather than silently degrading.
    """

    def __init__(self, limit: int) -> None:
        self.limit = max(1, limit)
        self.used = 0

    def take(self) -> None:
        if self.used >= self.limit:
            raise LLMBudgetExhausted(
                f"LLM call budget exhausted ({self.limit} calls) for one operation"
            )
        self.used += 1


class LLMOutputTruncated(LLMError):
    """The provider hit its output ceiling and the reply is still incomplete.

    Raised once the continuation budget is spent. Non-retryable on purpose:
    re-sending the same request truncates at the same place, so a retry buys the
    same partial text at full price.

    RC4-B1 P0-1: this error is the *enforcement* of "a truncated reply is never
    a result". Before it, a truncated JSON reply had two bad endings — an
    unparsable 502 (three identical calls, zero requirements), or worse, a
    successful parse of a half document salvaged by `_repair_truncated_json`
    that every layer downstream treated as the whole extraction.
    """

    def __init__(self, message: str, *, content_chars: int = 0, calls: int = 0,
                 partial_content: str | None = None):
        super().__init__(message, retryable=False)
        self.content_chars = content_chars
        self.partial_content = partial_content
        self.calls = calls


class AgentResult:
    def __init__(self, status: str, data: Any | None = None, run: AgentRun | None = None):
        self.status = status  # success | fallback | failed
        self.data = data
        self.run = run


def load_prompt(version: str) -> str:
    """version like "requirement/v1" -> prompts/requirement/v1.md."""
    path = PROMPTS_DIR / f"{version}.md"
    if not path.exists():
        raise FileNotFoundError(f"Prompt file not found: {path}")
    return path.read_text(encoding="utf-8")


class BaseAgent:
    """Abstract agent: loads prompt file, calls LLM, validates output against schema,
    records an AgentRun. Subclasses implement run()."""

    name: str = "base"
    prompt_version: str = "base/v1"
    output_schema: type[BaseModel] | None = None
    max_retries: int = 2  # §17.1: retry up to 2 times, per layer

    # Output budget for a single LLM call. 2048 was the RC4-B1 cliff: a real
    # 7-page RFP produced more JSON than it allows. Agents whose schema
    # genuinely does not fit in one call raise this (RequirementAgent); the rest
    # keep the historical budget and are protected by the continuation path
    # instead of failing (see `_call_json_with_continuation`).
    max_output_tokens: int = 2048

    @property
    def max_llm_calls(self) -> int:
        """§5.6 hard ceiling on LLM calls for one logical operation.

        Configurable so it can be tightened in an emergency without a code
        change. See _CallBudget for the 3x3=9 worst case this closes.
        """
        return get_settings().llm_max_calls_per_operation

    def __init__(self, llm: LLMClient | None = None):
        self.llm = llm or get_llm_client()

    # -- helpers -------------------------------------------------------------

    def _prompt(self) -> str:
        return load_prompt(self.prompt_version)

    def _fit_prompt(self, system_prompt: str, input_context: str) -> tuple[str, str]:
        """Trim `input_context` so the prompt fits the configured token budget.

        §5.6 requires token estimation and truncation at the prompt entry. Before
        Sprint 34 there was none anywhere: only the *audit record* truncated
        (`input_context[:10000]`), while the prompt actually sent was unbounded.
        A large project therefore produced an arbitrarily long — and arbitrarily
        expensive — request.

        Returns (possibly trimmed context, note describing the cut); the note is
        empty when nothing was trimmed.
        """
        budget = get_settings().llm_max_prompt_tokens
        room = budget - estimate_tokens(system_prompt)
        if room <= 0:
            # The prompt template alone exceeds the budget. Failing loudly beats
            # silently sending an over-budget request.
            raise HTTPException(
                status_code=500,
                detail=(
                    f"Prompt template for {self.prompt_version} exceeds the "
                    f"configured budget of {budget} tokens"
                ),
            )

        estimate = estimate_tokens(input_context)
        if estimate <= room:
            return input_context, ""

        # The marker is appended *after* trimming, so its own tokens have to be
        # reserved up front — otherwise the "fitted" result lands exactly
        # marker-length over budget (caught by the test asserting the sent
        # prompt fits, at 24021 vs 24000).
        room -= estimate_tokens(_TRUNCATION_MARKER)
        if room <= 0:
            raise HTTPException(
                status_code=500,
                detail="Prompt budget too small to truncate into",
            )

        # Proportional first cut, then shrink until the estimate fits. The
        # estimate is monotone in length, so this terminates.
        keep = max(1, int(len(input_context) * room / estimate))
        trimmed = input_context[:keep]
        while estimate_tokens(trimmed) > room and keep > 1:
            keep = int(keep * 0.9)
            trimmed = input_context[:keep]
        note = f"{len(trimmed)}/{len(input_context)} chars kept, budget {budget} tokens"
        return trimmed + _TRUNCATION_MARKER, note

    def _record(self, db: Session, project_id: str, task: str, input_context: str,
                status: str, output: str = "", model: str = "", prompt_version: str = "",
                tokens_in: int = 0, tokens_out: int = 0, latency_ms: float = 0.0,
                requested_model: str | None = None,
                actual_model: str | None = None,
                preserve_output: bool = False) -> AgentRun:
        # B2-02 (P1-01): the legacy `model` column mirrors `requested_model`
        # for newly created LLM runs. A caller that supplies the new audit
        # field without the legacy one still gets model == requested_model;
        # fallback runs (no provider request) keep model="".
        if model == "" and requested_model is not None:
            model = requested_model
        # IC-01/IC-04: these are DISPLAY slices, not evidence. The historical
        # literals (10000 / 20000) are now configurable so an operator can widen
        # them without a deploy, but nothing may read them as proof of what
        # reached the provider — that lives in `provider_wire_audits`, whose
        # `wire_text` column is unbounded and append-only.
        settings = get_settings()
        input_cap = settings.agent_run_input_audit_chars
        output_cap = settings.agent_run_output_audit_chars
        run = AgentRun(
            # D7 (Sprint 28 workbuddy P3): write the wall-clock completion time
            # explicitly instead of relying on PG now() (transaction start
            # time), so streaming runs are timestamped at actual completion.
            created_at=datetime.now(timezone.utc),
            project_id=project_id,
            agent_name=self.name,
            task=task,
            input_context=input_context[:input_cap] if input_cap > 0 else input_context,
            output=output[:output_cap] if output_cap > 0 and not preserve_output else output,
            model=model,
            requested_model=requested_model,
            actual_model=actual_model,
            prompt_version=prompt_version or self.prompt_version,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=latency_ms,
            status=status,
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        return run

    def _persist_wire_audit(self, db: Session, capture: wire_capture,
                            run: AgentRun) -> int:
        """Append the captured provider requests for one operation (IC-01).

        Never raises into the caller: an audit write failure must not turn a
        successful agent run into a 500. It is logged instead, and because the
        rows are what a FULL proof is checked against, their absence makes the
        proof fail closed (unproven -> PARTIAL), never silently pass.
        """
        settings = get_settings()
        if not settings.wire_audit_enabled:
            return 0
        records = capture.drain()
        if not records:
            return 0
        for record in records:
            record.agent_run_id = run.id
            record.project_id = run.project_id
            if not record.agent_name:
                record.agent_name = self.name
            if not record.task:
                record.task = run.task
        try:
            rows = persist_wire_records(
                db, records, agent_run_id=run.id,
                store_text=settings.wire_audit_store_text,
            )
            return len(rows)
        except Exception:  # pragma: no cover - defensive, audit-only path
            logger.exception(
                "agent %s: failed to persist %d wire audit rows for run %s",
                self.name, len(records), run.id,
            )
            db.rollback()
            return 0

    def _retry_backoff(self, attempt: int) -> None:
        """Exponential backoff between retries (§5.6, Sprint 47).

        attempt 0 -> base, attempt 1 -> 2x base. Kept as a method so tests can
        patch it instead of sleeping real seconds; the setting allows ops to
        tune without a deploy.
        """
        delay = get_settings().llm_retry_backoff_seconds * (2 ** attempt)
        if delay > 0:
            time.sleep(delay)

    def _call_json_with_continuation(
        self, messages: list[dict], max_tokens: int, budget: _CallBudget,
        trace: list[ProviderCallRecord] | None = None, purpose: str = "initial",
    ) -> tuple[dict | list, int, int]:
        """One JSON-shaped operation, continuing a reply the provider cut short.

        RC4-B1 P0-1. `finish_reason="length"` used to be a silent cliff: the
        provider reported the truncation and nobody read it. A real 7-page RFP
        produced three HTTP 200 replies, all cut mid-string, all re-sent
        identically, and the operation ended 502 with zero requirements — while
        a reply cut at an item boundary would instead have been *salvaged* by
        `_repair_truncated_json` into a valid-but-partial extraction that every
        layer below treated as the whole answer.

        The remedy is the document path's (agents/document_agent.py), applied to
        JSON: replay the partial assistant turn, ask for the remainder from the
        cut, and stitch. Two deliberate differences:

        * parts are joined with NO separator. The cut can land inside a JSON
          string, and a newline there is a control character — illegal in JSON —
          so `"\\n".join` would corrupt the very reply it is stitching.
        * a continuation is requested through `chat` (raw text) rather than
          `chat_json`. The model answers with the *remainder* of a document, so
          parsing that reply on its own is meaningless; only the stitched whole
          is parsed, and only once it is no longer flagged truncated. A salvaged
          fragment therefore can never be handed back as a complete result.

        Continuation calls are ordinary calls against the shared `_CallBudget`,
        so one operation still costs at most `llm_max_calls_per_operation`
        full-price calls (Sprint 34's bound is unchanged). When the budget runs
        dry mid-reply the operation fails with `LLMOutputTruncated` instead of
        returning the partial text.
        """
        content = ""
        total_prompt = 0
        total_completion = 0
        continuing = False
        base_messages = list(messages)

        def _record_call(
            call_purpose: str,
            result: object | None,
            json_ok: bool | None,
            error: Exception | None,
            started_at: float,
        ) -> None:
            """Attribute this call (RC4-B1 P0-1) — log it, and keep it if asked."""
            record = ProviderCallRecord(
                index=budget.used,
                purpose=call_purpose,
                outcome="error" if error is not None else "ok",
                finish_reason=_finish_reason(result) if result is not None else None,
                prompt_tokens=int(getattr(result, "prompt_tokens", 0) or 0),
                completion_tokens=int(getattr(result, "completion_tokens", 0) or 0),
                latency_ms=(
                    int(getattr(result, "latency_ms", 0) or 0)
                    or int((time.monotonic() - started_at) * 1000)
                ),
                json_ok=json_ok,
                error=str(error) if error is not None else None,
                # B2-02 (P1-01): per-call model identity. On a successful
                # response these come from the result (provider truth); on a
                # transport failure the request WAS made with the configured
                # model but no provider model exists — requested stays, actual
                # is None.
                requested_model=_result_requested_model(result, self.llm.model),
                actual_model=getattr(result, "actual_model", None),
            )
            if trace is not None:
                trace.append(record)
            _log_provider_call(self.name, record, budget)

        while True:
            try:
                budget.take()
            except LLMBudgetExhausted as exc:
                if not continuing:
                    # The budget was already spent before this reply existed —
                    # not a truncation. Report it as the budget failure it is.
                    raise
                raise LLMOutputTruncated(
                    "LLM reply was truncated by the output limit and the "
                    f"continuation budget ({budget.limit} calls for one "
                    f"operation) is spent after {len(content)} chars — refusing "
                    "to treat a partial result as complete",
                    content_chars=len(content),
                    calls=budget.used,
                    partial_content=content,
                ) from exc

            call_purpose = "continuation" if continuing else purpose
            started = time.monotonic()
            if not continuing:
                # First call goes through `chat_json` so the "one JSON call"
                # contract — and every test double that patches it — is intact.
                try:
                    result, data = self.llm.chat_json(messages, max_tokens=max_tokens)
                except LLMJSONError as exc:
                    if exc.finish_reason != "length":
                        _record_call(call_purpose, exc.result, False, exc, started)
                        # Genuinely malformed, not truncated: keep the §17.1
                        # behaviour (retry, then repair) untouched.
                        raise
                    # Truncated AND unparsable — the usual shape when the cut
                    # lands mid-string or right after a key, as in RC4-B1. The
                    # raw text is the continuation's starting point, not a
                    # result.
                    _record_call(call_purpose, exc.result, False, None, started)
                    result, data = exc.result, None
                except LLMError as exc:
                    # Transport/HTTP failure: no usage object exists.
                    _record_call(call_purpose, None, None, exc, started)
                    raise
                else:
                    _record_call(call_purpose, result, True, None, started)
                total_prompt += result.prompt_tokens
                total_completion += result.completion_tokens
                if _finish_reason(result) != "length":
                    # Truncation is the only path that leaves `data` unset, and
                    # it does not reach here.
                    return cast("dict | list", data), total_prompt, total_completion
                content = result.content
            else:
                # Continuation goes through `chat`, NOT `chat_json`: the model's
                # answer is the *remainder* of a JSON document, so parsing it on
                # its own is meaningless (and would raise for a perfectly good
                # continuation). Only the stitched whole is ever parsed.
                # IC-01: a continuation request is a distinct wire event and is
                # labelled as such — its payload contains the accumulated
                # partial output, so it is NOT evidence of fresh intake.
                set_capture_meta(purpose="continuation")
                try:
                    result = self.llm.chat(messages, max_tokens=max_tokens)
                except LLMError as exc:
                    _record_call(call_purpose, None, None, exc, started)
                    raise
                _record_call(call_purpose, result, None, None, started)
                total_prompt += result.prompt_tokens
                total_completion += result.completion_tokens
                content += result.content
                if _finish_reason(result) != "length":
                    return (
                        self.llm.parse_json_reply(content),
                        total_prompt,
                        total_completion,
                    )
            continuing = True
            # Built from the pristine base each time — one assistant turn with
            # the whole partial document, never an ever-growing transcript.
            messages = [
                *base_messages,
                {"role": "assistant", "content": content},
                {"role": "user", "content": _JSON_CONTINUATION_PROMPT},
            ]

    def _call_with_retry(self, messages: list[dict], max_tokens: int = 2048,
                         budget: _CallBudget | None = None,
                         trace: list[ProviderCallRecord] | None = None,
                         purpose: str = "initial") -> tuple[dict | list, int, int]:
        """§17.1 + §5.6: call LLM, retry only retryable errors, with backoff.

        A09: returns (data, prompt_tokens, completion_tokens) using the provider's
        real usage split, accumulated across retries/repair calls (no length guess).

        `budget` (Sprint 34) is the operation-wide call allowance; every attempt
        spends one. Exhausting it raises LLMBudgetExhausted, which is NOT
        retried — a spent budget cannot be retried into existence. Callers that
        pass none (the two dedupe judges) get an operation-local budget so a
        continuation cannot become an unbounded call loop.

        Sprint 47: retries used to fire on ANY LLMError with zero delay — a
        dead API key (401) burned three full-price calls, and a 429 was hit
        again immediately, deepening the throttle. Now a non-retryable error
        (4xx other than 429) fails on the first call, and retryable ones
        (429/5xx/transport) wait out an exponential backoff first.

        RC4-B1 P0-1: the actual call moved to `_call_json_with_continuation`,
        which continues a reply truncated by the output limit instead of
        re-sending the identical request and hoping.
        """
        if budget is None:
            budget = _CallBudget(self.max_llm_calls)
        last_error: Exception | None = None
        total_prompt = 0
        total_completion = 0
        for attempt in range(self.max_retries + 1):
            try:
                data, prompt_tokens, completion_tokens = (
                    self._call_json_with_continuation(
                        messages, max_tokens, budget,
                        trace=trace,
                        purpose=purpose if attempt == 0 else "retry",
                    )
                )
                total_prompt += prompt_tokens
                total_completion += completion_tokens
                return data, total_prompt, total_completion
            except LLMBudgetExhausted:
                # Must precede the generic handler below, which would retry it.
                raise
            except LLMError as exc:
                last_error = exc
                if not exc.retryable:
                    break
                if attempt < self.max_retries:
                    self._retry_backoff(attempt)
        raise last_error or LLMError("LLM call failed")

    def _call_stream(self, messages: list[dict], max_tokens: int = 2048,
                     on_delta=None, is_cancelled=None,
                     budget: _CallBudget | None = None,
                     trace: list[ProviderCallRecord] | None = None,
                     purpose: str = "initial") -> tuple[dict | list, int, int]:
        """Streaming variant of _call_with_retry (Sprint 28 A5).

        Accumulates deltas from `llm.chat_stream`, forwards each delta to
        `on_delta` (if given) for SSE fan-out, then parses the accumulated
        JSON with the same fence/truncation salvage as the blocking path.

        `is_cancelled` is passed down to the LLM stream reader so a client
        disconnect truly stops the upstream generation (A5 fix, D1/D5).

        RC4-B1 P0-1: the streaming path had the same silent-truncation hole as
        the blocking one — `chat_stream` discarded the provider's finish_reason,
        so a reply cut at max_tokens could be salvaged into a partial extraction
        and persisted as a success. It now branches on the same signal and
        continues the generation (deltas keep flowing to `on_delta`, so the UI
        shows one continuous answer).
        """
        if budget is None:
            budget = _CallBudget(self.max_llm_calls)
        base_messages = list(messages)
        content = ""
        total_prompt = 0
        total_completion = 0
        continuing = False
        while True:
            try:
                budget.take()
            except LLMBudgetExhausted as exc:
                if not continuing:
                    raise
                raise LLMOutputTruncated(
                    "streamed LLM reply was truncated by the output limit and "
                    f"the continuation budget ({budget.limit} calls for one "
                    f"operation) is spent after {len(content)} chars — refusing "
                    "to treat a partial result as complete",
                    content_chars=len(content),
                    calls=budget.used,
                    partial_content=content,
                ) from exc

            chunks: list[str] = []
            result = None
            started = time.monotonic()
            try:
                for piece in self.llm.chat_stream(messages, max_tokens=max_tokens,
                                                  is_cancelled=is_cancelled):
                    if isinstance(piece, str):
                        chunks.append(piece)
                        if on_delta is not None:
                            on_delta(piece)
                    else:
                        result = piece
            except LLMError as exc:
                # Includes LLMStreamCancelled (client abort) and transport
                # failures — attributed, so a stream that died mid-reply is not
                # confused with one that finished. B2-02: the request WAS made
                # with the configured model; no provider model was reliably
                # observed (the final ChatResult never arrived), so actual is
                # None — never guessed from the requested model.
                record = ProviderCallRecord(
                    index=budget.used,
                    purpose="continuation" if continuing else purpose,
                    outcome="error",
                    latency_ms=int((time.monotonic() - started) * 1000),
                    error=str(exc),
                    requested_model=self.llm.model,
                    actual_model=None,
                )
                if trace is not None:
                    trace.append(record)
                _log_provider_call(self.name, record, budget)
                raise
            if result is None:
                raise LLMError("LLM stream ended without a final result")
            record = ProviderCallRecord(
                index=budget.used,
                purpose="continuation" if continuing else purpose,
                outcome="ok",
                finish_reason=_finish_reason(result),
                prompt_tokens=int(getattr(result, "prompt_tokens", 0) or 0),
                completion_tokens=int(getattr(result, "completion_tokens", 0) or 0),
                latency_ms=int(getattr(result, "latency_ms", 0) or 0)
                or int((time.monotonic() - started) * 1000),
                requested_model=_result_requested_model(result, self.llm.model),
                actual_model=getattr(result, "actual_model", None),
            )
            if trace is not None:
                trace.append(record)
            _log_provider_call(self.name, record, budget)
            content += "".join(chunks)
            total_prompt += result.prompt_tokens
            total_completion += result.completion_tokens
            if _finish_reason(result) != "length":
                data = self.llm.parse_json_reply(content)
                return data, total_prompt, total_completion
            continuing = True
            messages = [
                *base_messages,
                {"role": "assistant", "content": content},
                {"role": "user", "content": _JSON_CONTINUATION_PROMPT},
            ]

    def _validate(self, data: Any) -> Any:
        if self.output_schema is None:
            return data
        return self.output_schema.model_validate(data)

    def run_llm(self, db: Session, project_id: str, task: str, input_context: str,
                system_prompt: str | None = None, max_tokens: int | None = None,
                stream: bool = False, on_stage=None, on_delta=None,
                is_cancelled=None) -> tuple[str, dict[str, Any], AgentRun]:
        """Execute the LLM path with retry + one repair (spec §17.1).

        `stream=True` switches the LLM call to streaming (Sprint 28 A5):
        text deltas are forwarded via `on_delta` and stage transitions via
        `on_stage("llm"|"repair")`; `is_cancelled()` (when provided) is polled
        between deltas so a client disconnect can stop the run early.

        `max_tokens` defaults to the agent's own `max_output_tokens` (RC4-B1
        P0-1: the hardcoded 2048 default was too small for real-world
        extraction and silently produced truncated JSON).

        Returns (status, data, run). Raises HTTPException 502 on final failure.
        """
        start = time.monotonic()
        if max_tokens is None:
            max_tokens = self.max_output_tokens
        if not self.llm.configured:
            if on_stage is not None:
                on_stage("fallback")
            return "fallback", {}, self._record(db, project_id, task, input_context, status="fallback")

        prompt = system_prompt or self._prompt()
        # Sprint 34: bound what actually goes on the wire. `input_context` used
        # to be sent verbatim — only the *audit record* truncated it — so a large
        # project could produce an arbitrarily long prompt.
        trimmed_context, truncation_note = self._fit_prompt(prompt, input_context)
        if truncation_note:
            logger.warning(
                "agent %s: input context truncated for %s (%s)",
                self.name, task, truncation_note,
            )
        messages = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": trimmed_context},
        ]
        data: dict | list = {}
        run: AgentRun | None = None
        # One budget for the whole operation, shared across both retry layers.
        budget = _CallBudget(self.max_llm_calls)
        # RC4-B1 P0-1: per-call attribution for this operation. Without it a
        # failure reads only as "3 calls exhausted", which cannot be told apart
        # from a truncation loop, a schema-repair loop or a transport retry —
        # and the remediation scope forbids fixing a guess.
        trace: list[ProviderCallRecord] = []
        schema_failures: list[dict[str, Any]] = []
        purpose = "initial"
        # IC-01: every request of this operation is captured at the transport
        # boundary. `truncation_note` rides along with the capture so each
        # recorded request is stamped "the assembled context was cut" — a
        # consumer can then never mistake the sent text for the whole input.
        with wire_capture(purpose=purpose, agent_name=self.name, task=task,
                          project_id=project_id,
                          truncation_note=truncation_note) as cap:
            for _attempt in range(self.max_retries + 1):
                try:
                    if stream:
                        if on_stage is not None:
                            on_stage("llm")
                        # The call (and any continuation of a truncated reply) is
                        # budgeted inside `_call_stream` (RC4-B1 P0-1).
                        data, tokens_in, tokens_out = self._call_stream(
                            messages, max_tokens=max_tokens,
                            on_delta=on_delta, is_cancelled=is_cancelled,
                            budget=budget, trace=trace, purpose=purpose,
                        )
                    else:
                        data, tokens_in, tokens_out = self._call_with_retry(
                            messages, max_tokens=max_tokens, budget=budget,
                            trace=trace, purpose=purpose,
                        )
                except LLMStreamCancelled:
                    # Client-aborted stream: propagate to the streaming runner so it
                    # records `aborted` (never failed/502). A5 fix (D1).
                    raise
                except LLMError as exc:
                    latency = int((time.monotonic() - start) * 1000)
                    failure_output = f"{exc}{_summarize_trace(trace)}"
                    partial_reply = (
                        {"content": exc.partial_content, "complete": False, "kind": "accumulated model text, not raw HTTP"}
                        if isinstance(exc, LLMOutputTruncated) and exc.partial_content is not None else None
                    )
                    if schema_failures:
                        # 修复截断/传输失败不能覆盖触发修复的原始Schema错误。
                        repair_failure_evidence = {
                            **schema_failures[0],
                            "schema_failure_history": schema_failures,
                            "repair_attempted": True,
                            "subsequent_failure": type(exc).__name__,
                            "calls_used": budget.used,
                            "call_limit": budget.limit,
                            "partial_reply": partial_reply,
                        }
                        failure_output = (
                            f"{exc}\n[schema-failure]\n"
                            + json.dumps(repair_failure_evidence, ensure_ascii=False, default=str)
                            + _summarize_trace(trace)
                        )
                    elif partial_reply is not None:
                        failure_output = (f"{exc}\n[partial-model-output]\n"
                                          + json.dumps(partial_reply, ensure_ascii=False)
                                          + _summarize_trace(trace))
                    # B2-02 (P1-01): failure semantics — requested_model is the
                    # model that was actually requested (a provider request DID
                    # happen), actual_model is the last provider-returned model
                    # observed before the failure (None if none was ever observed,
                    # e.g. transport failure before any valid response). The
                    # per-call trace in `output` keeps the call-by-call facts.
                    run = self._record(db, project_id, task, input_context, status="failed",
                                       output=failure_output,
                                       model=self.llm.model,
                                       requested_model=self.llm.model,
                                       actual_model=_last_observed_actual_model(trace),
                                       tokens_in=sum(record.prompt_tokens for record in trace),
                                       tokens_out=sum(record.completion_tokens for record in trace),
                                       latency_ms=latency,
                                       preserve_output=bool(schema_failures) or partial_reply is not None)
                    self._persist_wire_audit(db, cap, run)
                    # Sprint 47 (P1-12): the vendor error body (endpoint internals,
                    # model IDs, request fragments) must not cross the API boundary.
                    # The full text stays in the AgentRun audit row and the server
                    # log; the client gets a fixed wording plus the audit reference.
                    logger.exception(
                        "agent %s LLM call failed for task %r (run %s)",
                        self.name, task, run.id,
                    )
                    raise HTTPException(
                        status_code=502,
                        detail=(
                            f"Agent {self.name} failed: upstream LLM call error "
                            f"(recorded as AgentRun {run.id})"
                        ),
                    ) from exc
                try:
                    validated = self._validate(data)
                except ValidationError as exc:
                    schema_failures.append({
                        "failure_kind": "schema_validation",
                        "errors": exc.errors(include_url=False, include_input=False, include_context=False),
                        "parsed_output": data,
                    })
                    if budget.used >= budget.limit or _attempt >= self.max_retries:
                        # A denied repair must not replace the original schema
                        # failure with a generic budget/upstream error. Keep the
                        # parsed response (not a reconstructed HTTP envelope)
                        # and precise validation locations before leaving.
                        evidence = json.dumps({
                            "failure_kind": "schema_validation",
                            "errors": exc.errors(include_url=False, include_input=False, include_context=False),
                            "parsed_output": data,
                            "repair_sent": False,
                            "calls_used": budget.used,
                            "call_limit": budget.limit,
                        }, ensure_ascii=False, default=str)
                        run = self._record(
                            db, project_id, task, input_context, status="failed",
                            output=(f"Schema validation failed after {_attempt + 1} attempts "
                                    f"({budget.used} LLM calls, budget {budget.limit})"
                                    f"\n[schema-failure]\n{evidence}{_summarize_trace(trace)}"),
                            model=self.llm.model, requested_model=self.llm.model,
                            actual_model=_last_observed_actual_model(trace),
                            tokens_in=sum(record.prompt_tokens for record in trace),
                            tokens_out=sum(record.completion_tokens for record in trace),
                            latency_ms=int((time.monotonic() - start) * 1000),
                            preserve_output=True,
                        )
                        self._persist_wire_audit(db, cap, run)
                        raise HTTPException(
                            status_code=502,
                            detail=f"Agent {self.name} output failed schema validation (recorded as AgentRun {run.id})",
                        ) from exc
                    # Schema mismatch -> feed the bad output back so the NEXT attempt
                    # is an actual repair (§17.1).
                    #
                    # Sprint 30 阶段 1.5: this used to be gated on `attempt >= 1`,
                    # with a bare `continue` for attempt 0. Because `messages` was
                    # left untouched on that path, the first retry re-sent a
                    # byte-identical request to the provider — a full-price call that
                    # could not produce a different result. The repair prompt is now
                    # built on the first failure instead. Attempt count is unchanged
                    # (max_retries + 1); the total call budget is capped by the
                    # shared _CallBudget above (Sprint 34).
                    if on_stage is not None:
                        on_stage("repair")
                    serialized_data = json.dumps(data, ensure_ascii=False, default=str)
                    repair_msg = (
                        f"上次输出不符合 JSON Schema，错误如下：\n{str(exc)[:1500]}\n"
                        "请仅修正上述结构错误并重新输出完整合法的 JSON 对象（不要输出额外说明）。"
                    )
                    messages = [
                        {"role": "system", "content": prompt},
                        {"role": "user", "content": trimmed_context},
                        {"role": "assistant", "content": serialized_data[:6000]},
                        {"role": "user", "content": repair_msg},
                    ]
                    # The next call is a repair pass, not a fresh attempt: naming it
                    # on the trace is what separates "the model kept returning a
                    # malformed document" from "the reply was too long".
                    purpose = "schema_repair"
                    set_capture_meta(purpose=purpose)
                    continue
                latency = int((time.monotonic() - start) * 1000)
                run = self._record(db, project_id, task, input_context, status="success",
                                   output=str(data), model=self.llm.model,
                                   requested_model=self.llm.model,
                                   actual_model=_last_observed_actual_model(trace),
                                   tokens_in=tokens_in, tokens_out=tokens_out,
                                   latency_ms=latency)
                self._persist_wire_audit(db, cap, run)
                return "success", validated.model_dump() if hasattr(validated, "model_dump") else validated, run

            latency = int((time.monotonic() - start) * 1000)
            # Report how many calls the operation actually spent — that number is
            # what cost the money, and it is the first thing you want when a run
            # fails.
            run = self._record(
                db, project_id, task, input_context, status="failed",
                output=(
                    f"Schema validation failed after {self.max_retries + 1} attempts "
                    f"({budget.used} LLM calls, budget {budget.limit})"
                    f"{_summarize_trace(trace)}"
                ),
                model=self.llm.model,
                requested_model=self.llm.model,
                actual_model=_last_observed_actual_model(trace),
                latency_ms=latency,
            )
            self._persist_wire_audit(db, cap, run)
            raise HTTPException(status_code=502, detail=f"Agent {self.name} output failed schema validation")

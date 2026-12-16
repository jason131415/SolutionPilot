"""Document Agent (spec §14): LLM-authored project documents.

Unlike JSON-schema agents, documents are free-form Markdown, so this agent
uses LLMClient.chat (plain text) with §17.1 retry semantics. Statuses:
- success: LLM produced non-trivial content (caller persists source_type="llm")
- fallback: LLM not configured (caller uses template)
- failed:   LLM call failed after retries (caller uses template, run records why)

B2-02 (RC4 Exit Review P1-01): this agent must record the SAME model
semantics as BaseAgent — legacy `model` mirrors the requested model, never
the provider-returned one. Success/failure record `requested_model` (what
this product sent) and `actual_model` (strictly what the provider returned,
None when the provider reported no model field). Continuations that return
different provider models keep the change in the per-call structured log
(ProviderCallRecord), so A → B is never lost.
"""
from __future__ import annotations

import json
import logging
import time

from sqlalchemy.orm import Session

from app.agents.base_agent import (
    BaseAgent,
    LLMBudgetExhausted,
    ProviderCallRecord,
    _CallBudget,
    _log_provider_call,
    _summarize_trace,
)
from app.ai.llm_client import LLMError

logger = logging.getLogger(__name__)


class DocumentAgent(BaseAgent):
    name = "document"
    prompt_version = "document/v1"

    # B2-R4 文档降级留痕：本次调用的降级出口。文档生成有三条降级路径
    # （未配置 / 预算耗尽 / 调用失败），历史实现无法事后回答走了哪一条。
    # 这里用**声明过的实例字段**而不是给 AgentRun 动态挂属性：后者 mypy
    # 不可见、且不会随 run 落库，等于没留痕。调用方
    # （services/documents.py）读这个字段写入 document.generation_audit。
    degradation_reason: str | None = None

    def run_document(
        self, db: Session, project_id: str, task: str, input_context: str
    ) -> tuple[str, str, object]:
        """Returns (status, content, run). Content empty unless success.

        `self.degradation_reason` is set as a side effect and is the only
        channel carrying *which* degradation happened.
        """
        start = time.monotonic()
        self.degradation_reason = None
        if not self.llm.configured:
            run = self._record(db, project_id, task, input_context, status="fallback")
            self.degradation_reason = "llm_not_configured"
            return "fallback", "", run

        prompt = self._prompt()
        # Sprint 47 (P0-2): this path used to send `input_context` verbatim —
        # `_fit_prompt` only existed on the run_llm path, so a large project's
        # document context (inputs + requirements + blueprint + components +
        # risks, assembled in services/documents.py) went out unbounded.
        trimmed_context, truncation_note = self._fit_prompt(prompt, input_context)
        if truncation_note:
            logger.warning(
                "agent %s: document context truncated for %s (%s)",
                self.name, task, truncation_note,
            )
        messages = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": trimmed_context},
        ]
        # Sprint 47 (P0-2): the retry loop also bypassed `_CallBudget` — the
        # hardcoded max_retries+1 calls ignored `llm_max_calls_per_operation`,
        # so tightening the setting had no effect on the document path.
        budget = _CallBudget(self.max_llm_calls)
        # B2-02: per-call model facts (requested / actual) go to the server
        # structured log — the document's `output` IS the document itself, so
        # unlike the JSON agents this path cannot append a trace to it. The
        # run-level `actual_model` below is the last provider-observed model.
        trace: list[ProviderCallRecord] = []
        observed_actual: str | None = None

        def _record_call(call_purpose: str, result, error: Exception | None,
                         started_at: float) -> None:
            record = ProviderCallRecord(
                index=budget.used,
                purpose=call_purpose,
                outcome="error" if error is not None else "ok",
                finish_reason=getattr(result, "finish_reason", None) if result is not None else None,
                prompt_tokens=int(getattr(result, "prompt_tokens", 0) or 0),
                completion_tokens=int(getattr(result, "completion_tokens", 0) or 0),
                latency_ms=int(getattr(result, "latency_ms", 0) or 0)
                or int((time.monotonic() - started_at) * 1000),
                error=str(error) if error is not None else None,
                requested_model=(getattr(result, "requested_model", None)
                                 or self.llm.model),
                actual_model=getattr(result, "actual_model", None),
            )
            trace.append(record)
            _log_provider_call(self.name, record, budget)

        last_error: Exception | None = None
        content = ""
        call_purpose = "initial"
        # B2-R4: 预算耗尽与普通调用失败都以 template 兜底，但审计上必须能
        # 区分是哪一种，所以单独记一个标记（take() 抛出的就是它）。
        budget_exhausted = False
        for attempt in range(self.max_retries + 1):
            try:
                budget.take()
                # 8192 = deepseek-chat's output ceiling. The prompt demands
                # complete coverage (no length cap); the largest deliverable
                # (solution_proposal, full requirement + component + review
                # coverage) genuinely exceeds one call, so instead of dropping
                # the truncated half we continue from the cut (see below).
                started = time.monotonic()
                call_purpose = "retry" if attempt else "initial"
                result = self.llm.chat(messages, temperature=0.4, max_tokens=8192)
                _record_call(call_purpose, result, None, started)
                if result.actual_model is not None:
                    observed_actual = result.actual_model
                content = result.content
                while result.finish_reason == "length":
                    # Truncated deliverable must never be persisted silently:
                    # ask the model to pick up exactly where it stopped and
                    # stitch the parts. When the budget runs dry mid-document
                    # the take() below raises and the run fails to template —
                    # an honest failure, not half a document.
                    budget.take()
                    cont_messages = messages + [
                        {"role": "assistant", "content": content},
                        {
                            "role": "user",
                            "content": (
                                "你上一条输出因长度限制被截断了。请从中断处"
                                "无缝继续输出文档剩余部分：不要重复已输出的"
                                "内容，不要输出任何前言或解释，直接接着写正文，"
                                "直到文档完整结束。"
                            ),
                        },
                    ]
                    started = time.monotonic()
                    call_purpose = "continuation"
                    result = self.llm.chat(cont_messages, temperature=0.4, max_tokens=8192)
                    _record_call("continuation", result, None, started)
                    if result.actual_model is not None:
                        observed_actual = result.actual_model
                    # "\n" rather than "\n\n": the cut can land mid-sentence
                    # or mid-table-row, and a blank line would widen the seam.
                    content = content.rstrip() + "\n" + result.content.lstrip()
                content = content.strip()
                run = self._record(
                    db, project_id, task, input_context,
                    status="success",
                    output=content,
                    # B2-02: legacy model mirrors the REQUESTED model — never
                    # the provider-returned one — matching BaseAgent.
                    model=self.llm.model,
                    requested_model=self.llm.model,
                    actual_model=observed_actual,
                    tokens_in=sum(record.prompt_tokens for record in trace),
                    tokens_out=sum(record.completion_tokens for record in trace),
                    latency_ms=int((time.monotonic() - start) * 1000),
                )
                return "success", content, run
            except LLMBudgetExhausted as exc:
                # A spent budget cannot be retried into existence (Sprint 34).
                last_error = exc
                budget_exhausted = True
                break
            except LLMError as exc:
                last_error = exc
                # B2-02: the failed attempt itself is attributed (requested
                # stays, actual stays None for a transport failure).
                _record_call(call_purpose, None, exc, time.monotonic())
                # §5.6 (Sprint 47): 4xx fails immediately; only 429/5xx/
                # transport errors retry, and only after a backoff.
                if not exc.retryable:
                    break
                if attempt < self.max_retries:
                    self._retry_backoff(attempt)
        latency = int((time.monotonic() - start) * 1000)
        failure_output = str(last_error)
        if content:
            failure_output += "\n[partial-model-output]\n" + json.dumps(
                {"content": content, "complete": False, "kind": "last accumulated model text, not raw HTTP"},
                ensure_ascii=False,
            )
        failure_output += _summarize_trace(trace)
        run = self._record(
            db, project_id, task, input_context,
            status="failed",
            output=failure_output,
            # B2-02: same semantics as BaseAgent's failure path —
            # requested_model is what was requested; actual_model is the last
            # provider-returned model observed before the failure (None when
            # none was ever observed).
            model=self.llm.model,
            requested_model=self.llm.model,
            actual_model=observed_actual,
            tokens_in=sum(record.prompt_tokens for record in trace),
            tokens_out=sum(record.completion_tokens for record in trace),
            latency_ms=latency,
            preserve_output=bool(content),
        )
        # B2-R4 文档降级留痕：区分「续写/调用预算耗尽」与「普通调用失败」，
        # 两者都回退到模板，但事后必须能回答是哪一种降级。
        self.degradation_reason = (
            "llm_budget_exhausted" if budget_exhausted else "llm_call_failed"
        )
        return "failed", "", run

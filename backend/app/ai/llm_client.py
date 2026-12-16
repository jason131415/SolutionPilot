"""OpenAI-compatible LLM client (spec §14: LLM Client layer)."""
from __future__ import annotations

import json
import time

import httpx

from app.ai.wire_audit import record_wire
from app.ai.request_budget import BudgetDenied, provider_http_client
from app.core.config import get_settings


class ChatResult:
    def __init__(self, content: str, model: str, prompt_tokens: int,
                 completion_tokens: int, latency_ms: int,
                 finish_reason: str | None = None,
                 requested_model: str | None = None,
                 actual_model: str | None = None):
        self.content = content
        # B2-02 (P1-01): legacy compatibility field — provider-returned model
        # when the provider reported one, otherwise the requested model
        # (historical `data.get("model", self.model)` behavior). Not
        # audit-grade: consumers that attribute costs / models must use
        # `requested_model` / `actual_model`.
        self.model = model
        # The model name this product sent in the request payload.
        self.requested_model = requested_model
        # The model name the provider actually returned. Strictly
        # provider-observed: None means the provider did NOT return a model
        # field — never a client-side fallback to the requested model.
        self.actual_model = actual_model
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.latency_ms = latency_ms
        # "stop" = natural end; "length" = hit max_tokens mid-output. Callers
        # that need complete deliverables (documents) must check this.
        self.finish_reason = finish_reason


def _is_retryable_status(status_code: int) -> bool:
    """§5.6 retry classification: only 429 and 5xx are worth a retry.

    Any other 4xx (400/401/404/422...) is a client or configuration fault —
    the provider rejected the request itself, so an immediate identical retry
    can only fail again at full price.
    """
    return status_code == 429 or status_code >= 500


class LLMError(Exception):
    """Raised when the LLM call itself fails (network/HTTP).

    `retryable` implements §5.6 (Sprint 47): only 429 / 5xx / transport-level
    failures (connect error, timeout) may be retried — retrying a 4xx burns a
    full-price call on a request the provider has already told us is wrong.
    Plain `LLMError(msg)` defaults to retryable=True so generic/transient
    failures keep the pre-Sprint-47 behaviour; classified raise sites pass the
    flag explicitly.
    """

    def __init__(self, message: str, *, retryable: bool = True,
                 status_code: int | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.status_code = status_code


class LLMStreamCancelled(LLMError):
    """Raised inside `chat_stream` when `is_cancelled()` turns True mid-stream
    (Sprint 28 A5 fix, D1): the caller wants to abort, so the upstream HTTP
    stream is closed immediately instead of running to completion."""

    def __init__(self, message: str):
        # A client abort is deliberate, never a candidate for retry.
        super().__init__(message, retryable=False)


class LLMJSONError(LLMError):
    """A JSON-shaped reply that could not be parsed — with the provider's verdict.

    "The reply is malformed" and "the reply was cut off by `max_tokens`" need
    *different remedies*: the first is worth a repair attempt, the second is
    worth continuing from the cut. Retrying either one unchanged just truncates
    in the same place again. Before RC4-B1 the distinction was unrecoverable —
    `chat_json` collapsed both into `LLMError("LLM reply is not valid JSON")`,
    so the agent layer could not see that the provider had already told it
    `finish_reason="length"`. Three identical HTTP 200s later the operation died
    as a 502 with zero results.

    Carrying `result` (and therefore `finish_reason`) plus the raw `content`
    keeps that signal reachable without changing the successful return type.
    """

    def __init__(self, message: str, *, result: "ChatResult", content: str):
        # Retryable stays True: for a genuinely malformed reply the existing
        # repair/retry semantics (§17.1) are correct and unchanged. A truncated
        # reply no longer reaches this path as a failure — the agent continues
        # it instead (BaseAgent._call_json_with_continuation).
        super().__init__(message, retryable=True)
        self.result = result
        self.content = content

    @property
    def finish_reason(self) -> str | None:
        return self.result.finish_reason


def get_llm_client() -> LLMClient:
    """Return the LLM client selected by settings (RC2).

    LLM_PROVIDER=fake selects the deterministic FakeLLMClient used by the
    Golden Path E2E suite. It is a test/CI-only provider: enabling it with
    any APP_ENV other than "test" is a configuration error and fails fast
    (production must never silently swap in fake output). Default ""
    returns the real OpenAI-compatible client, whose behavior is unchanged.
    """
    settings = get_settings()
    if settings.llm_provider == "fake":
        if settings.app_env != "test":
            raise RuntimeError(
                "LLM_PROVIDER=fake is a test/CI-only provider and requires "
                f"APP_ENV=test (got APP_ENV={settings.app_env!r})."
            )
        from app.ai.fake_llm import FakeLLMClient
        return FakeLLMClient()
    return LLMClient()


class LLMClient:
    def __init__(self):
        settings = get_settings()
        self.base_url = settings.llm_api_base
        self.api_key = settings.llm_api_key
        self.model = settings.llm_model
        self.timeout = settings.llm_timeout

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.api_key.strip())

    def chat(self, messages: list[dict], temperature: float = 0.2,
             max_tokens: int = 2048) -> ChatResult:
        if not self.configured:
            raise LLMError("LLM not configured: LLM_API_KEY is empty", retryable=False)
        start = time.monotonic()
        url = f"{self.base_url.rstrip('/')}/chat/completions"
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if get_settings().llm_retest_mode and get_settings().llm_retest_thinking:
            payload["thinking"] = {"type": get_settings().llm_retest_thinking}
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        # IC-01: the payload dict above is the last in-process representation of
        # this request; `json=payload` is what turns it into wire bytes. Capture
        # it here so intake proof can be checked against the real thing instead
        # of against the pre-fit `input_context` stored on AgentRun.
        if get_settings().wire_audit_enabled and not get_settings().llm_retest_mode:
            record_wire(payload, stream=False)
        try:
            with provider_http_client(self.timeout) as client:
                resp = client.post(url, json=payload, headers=headers)
        except BudgetDenied as exc:
            raise LLMError(str(exc), retryable=False) from exc
        except httpx.HTTPError as exc:
            # Transport failure (connect error / timeout): retryable per §5.6.
            raise LLMError(f"LLM request failed: {exc}") from exc
        if resp.status_code != 200:
            raise LLMError(
                f"LLM returned {resp.status_code}: {resp.text[:300]}",
                retryable=_is_retryable_status(resp.status_code),
                status_code=resp.status_code,
            )
        latency_ms = int((time.monotonic() - start) * 1000)
        try:
            data = resp.json()
            choice = data["choices"][0]
            content = choice["message"]["content"]
            usage = data.get("usage", {})
            finish_reason = choice.get("finish_reason")
            if finish_reason is not None and (not isinstance(finish_reason, str) or not finish_reason):
                raise ValueError("invalid finish_reason")
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise LLMError(f"Malformed LLM response: {resp.text[:300]}") from exc
        # B2-02 (P1-01): provider truth vs client fallback must stay
        # distinguishable. `actual_model` is ONLY the provider-returned
        # field — if the response body has no "model" key it stays None and
        # is never silently replaced with the requested model.
        provider_model = data.get("model")
        return ChatResult(
            content=content,
            # Legacy compatibility: provider model when present, else the
            # requested model (pre-B2-02 behavior).
            model=provider_model or self.model,
            requested_model=self.model,
            actual_model=provider_model,
            prompt_tokens=int(usage.get("prompt_tokens", 0)),
            completion_tokens=int(usage.get("completion_tokens", 0)),
            latency_ms=latency_ms,
            finish_reason=finish_reason,
        )

    def chat_json(self, messages: list[dict], temperature: float = 0.2,
                  max_tokens: int = 2048) -> tuple[ChatResult, dict | list]:
        """Chat and parse the reply as JSON. Raises LLMError on unparsable JSON.

        Truncated replies (LLM hit max_tokens mid-JSON) are salvaged by
        `_repair_truncated_json` before giving up — fixes the recurring
        "LLM reply is not valid JSON" 502 on long solution/review outputs.

        On failure the error is an `LLMJSONError` carrying the raw reply and the
        provider's `finish_reason`, so the caller can tell a malformed answer
        from a truncated one (RC4-B1 P0-1: the second must be *continued*, not
        re-sent identically, and must never be accepted as complete).
        """
        result = self.chat(messages, temperature=temperature, max_tokens=max_tokens)
        try:
            return result, self.parse_json_reply(result.content)
        except LLMError as exc:
            raise LLMJSONError(
                str(exc), result=result, content=result.content
            ) from exc

    def parse_json_reply(self, content: str) -> dict | list:
        """Parse a (possibly fenced / truncated) LLM text reply as JSON.

        Shared by the blocking path and the streaming path (Sprint 28 A5):
        strip ```json fences, then salvage a JSON document truncated mid-stream
        by max_tokens. Raises LLMError when nothing parses.
        """
        cleaned = _strip_json_fence(content)
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            repaired = _repair_truncated_json(cleaned)
            if repaired is not None:
                return repaired
            raise LLMError(f"LLM reply is not valid JSON: {content[:300]}") from None

    def chat_stream(self, messages: list[dict], temperature: float = 0.2,
                    max_tokens: int = 2048, is_cancelled=None):
        """Stream a chat completion (OpenAI-compatible `stream: true` SSE).

        Yields each text delta as a str, then a final `ChatResult` with the
        full accumulated content, model and (when the provider reports it)
        usage. Raises LLMError on request/HTTP failures. A client-side abort
        (generator closed early) stops the HTTP stream cleanly.

        `is_cancelled` (callable -> bool, Sprint 28 A5 fix, D1) is polled on
        every SSE line: once it returns True the upstream HTTP response is
        closed and `LLMStreamCancelled` is raised, so the agent aborts instead
        of burning the rest of the generation.

        Usage:
            result = None
            for piece in client.chat_stream(messages, is_cancelled=cancel_fn):
                if isinstance(piece, str):
                    ...  # delta
                else:
                    result = piece
        """
        if not self.configured:
            raise LLMError("LLM not configured: LLM_API_KEY is empty", retryable=False)
        url = f"{self.base_url.rstrip('/')}/chat/completions"
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            # Sprint 48 (P1-13): ask the provider to append a usage chunk at
            # the end of the stream. Without it most OpenAI-compatible
            # providers send no usage at all, and streaming runs recorded
            # tokens_in/out = 0 — indistinguishable from "cost nothing" in the
            # usage stats. Providers that ignore the field behave as before.
            "stream_options": {"include_usage": True},
        }
        if get_settings().llm_retest_mode and get_settings().llm_retest_thinking:
            payload["thinking"] = {"type": get_settings().llm_retest_thinking}
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        # IC-01: same capture on the streaming exit (the payload literal here is
        # structurally separate from the blocking one — both are covered).
        if get_settings().wire_audit_enabled and not get_settings().llm_retest_mode:
            record_wire(payload, stream=True)
        try:
            with provider_http_client(self.timeout) as client:
                with client.stream("POST", url, json=payload, headers=headers) as resp:
                    if resp.status_code != 200:
                        raise LLMError(
                            f"LLM returned {resp.status_code}: {resp.text[:300]}",
                            retryable=_is_retryable_status(resp.status_code),
                            status_code=resp.status_code,
                        )
                    start = time.monotonic()
                    chunks: list[str] = []
                    usage: dict = {}
                    # B2-02 (P1-01): `model` keeps legacy fallback semantics
                    # (requested until the provider reports one), while
                    # `provider_model` records ONLY what the stream actually
                    # returned — None when no SSE chunk ever carried "model".
                    model = self.model
                    provider_model: str | None = None
                    finish_reason: str | None = None
                    for line in resp.iter_lines():
                        if is_cancelled is not None and is_cancelled():
                            resp.close()  # real abort: drop the upstream stream
                            raise LLMStreamCancelled("stream cancelled by client")
                        if not line or not line.startswith("data:"):
                            continue
                        data = line[len("data:"):].strip()
                        if not data or data == "[DONE]":
                            break
                        try:
                            obj = json.loads(data)
                        except ValueError:
                            continue
                        # B2-02 follow-up: the provider's model field is an
                        # observable fact on ANY successfully parsed SSE chunk —
                        # content chunks, usage-only chunks (choices=[]), and
                        # final-metadata chunks alike. It must not depend on
                        # `choices` being non-empty, or a provider that reports
                        # its model only on the usage chunk would be recorded
                        # as actual_model=None. Last provider-observed model
                        # wins (A → B across a stream).
                        if obj.get("model"):
                            provider_model = obj["model"]
                            model = provider_model
                        choices = obj.get("choices") or []
                        if choices:
                            delta = (choices[0].get("delta") or {}).get("content")
                            if delta:
                                chunks.append(delta)
                                yield delta
                            # RC4-B1 P0-1: the delta chunks carry the provider's
                            # own end-of-generation verdict; ignoring it made the
                            # streaming path unable to tell a complete JSON reply
                            # from one cut off at max_tokens (which the salvage
                            # step could then hand back as a "valid" partial).
                            terminal = choices[0].get("finish_reason")
                            if terminal is not None:
                                if not isinstance(terminal, str) or not terminal or finish_reason is not None:
                                    raise LLMError("Malformed LLM stream finish_reason", retryable=False)
                                finish_reason = terminal
                        if obj.get("usage"):
                            usage = obj["usage"]
                    yield ChatResult(
                        content="".join(chunks),
                        model=model,
                        requested_model=self.model,
                        actual_model=provider_model,
                        prompt_tokens=int(usage.get("prompt_tokens", 0)),
                        completion_tokens=int(usage.get("completion_tokens", 0)),
                        latency_ms=int((time.monotonic() - start) * 1000),
                        finish_reason=finish_reason,
                    )
        except BudgetDenied as exc:
            raise LLMError(str(exc), retryable=False) from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"LLM stream failed: {exc}") from exc


_JSON_CLOSERS = (
    '"', ']', '}', '"]', '"}', ']}', '}]', ']]', '}}',
    '"]}', '"}]', '"]}]', '"]}}', ']]}', ']}}',
)


def _repair_truncated_json(content: str) -> dict | list | None:
    """Salvage a JSON document truncated mid-stream (e.g. by max_tokens).

    Walk from the full text towards the front: at each prefix try the plain text
    then the text plus one closing-bracket combination (quote / `]` / `}` /
    `]}` / `"]}` ...). The first successful parse is the longest salvageable
    prefix, so it keeps the maximum data. Returns None if nothing parses.
    Missing tail fields are simply absent — never filled with fabricated data.
    """
    stripped = content.rstrip()
    if not stripped:
        return None
    for _ in range(40):
        try:
            return json.loads(stripped)
        except json.JSONDecodeError:
            pass
        for closer in _JSON_CLOSERS:
            try:
                return json.loads(stripped + closer)
            except json.JSONDecodeError:
                continue
        # drop the trailing partial line and keep searching
        try:
            # locate last newline in the whole remaining text
            cut = stripped.rfind("\n")
        except Exception:
            cut = -1
        if cut <= 0:
            break
        stripped = stripped[:cut].rstrip()
    return None


def _strip_json_fence(text: str) -> str:
    """Strip ```json ... ``` markdown fences some LLMs wrap JSON replies in."""
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        stripped = "\n".join(lines).strip()
    return stripped

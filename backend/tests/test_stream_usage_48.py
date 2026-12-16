"""Sprint 48 (P1-13): streaming runs must record real token usage.

`chat_stream` never asked for usage, and most OpenAI-compatible providers send
none by default — every streaming run persisted tokens_in/out = 0, silently
under-counting the cost stats with no way to tell "free" from "unmeasured".
The fix is one payload field; these tests pin both halves (ask + parse).
"""
from __future__ import annotations

import pytest

import app.ai.llm_client as llm_client_module
from app.ai.llm_client import LLMClient
from app.core.config import get_settings


class _FakeStreamResp:
    status_code = 200

    def __init__(self, lines: list[str]):
        self._lines = lines

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def iter_lines(self):
        yield from self._lines

    def close(self):
        pass


class _FakeStreamClient:
    """Stands in for httpx.Client: captures the payload, replays SSE lines."""

    def __init__(self, lines: list[str]):
        self._lines = lines
        self.captured_payload: dict | None = None

    def __call__(self, timeout=None):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def stream(self, method, url, json=None, headers=None):
        self.captured_payload = json
        return _FakeStreamResp(self._lines)


def test_stream_requests_usage_and_records_it(monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    fake = _FakeStreamClient([
        'data: {"choices": [{"delta": {"content": "{\\"a\\": 1}"}}]}',
        # OpenAI-compatible usage chunk: empty choices, populated usage
        'data: {"choices": [], "usage": {"prompt_tokens": 123, "completion_tokens": 45}}',
        "data: [DONE]",
    ])
    monkeypatch.setattr(llm_client_module.httpx, "Client", fake)
    client = LLMClient()

    pieces = list(client.chat_stream([{"role": "user", "content": "hi"}]))
    result = pieces[-1]

    # 1. the ask: payload must opt into usage streaming
    assert fake.captured_payload is not None
    assert fake.captured_payload.get("stream_options") == {"include_usage": True}, (
        "stream payload does not request usage — streaming tokens will be 0 again"
    )
    # 2. the parse: the usage chunk must land on the final ChatResult
    assert not isinstance(result, str)
    assert result.prompt_tokens == 123
    assert result.completion_tokens == 45


def test_stream_without_usage_chunk_still_works(monkeypatch) -> None:
    """Providers ignoring stream_options behave as before: tokens 0, no crash."""
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    fake = _FakeStreamClient([
        'data: {"choices": [{"delta": {"content": "ok"}}]}',
        "data: [DONE]",
    ])
    monkeypatch.setattr(llm_client_module.httpx, "Client", fake)
    client = LLMClient()

    pieces = list(client.chat_stream([{"role": "user", "content": "hi"}]))
    result = pieces[-1]
    assert not isinstance(result, str)
    assert result.prompt_tokens == 0 and result.completion_tokens == 0


# ---- B2-02 follow-up: provider model observed on ANY successfully parsed
# ---- SSE chunk, including usage-only / final-metadata chunks (choices=[]).


def test_model_08b_stream_model_on_usage_only_chunk(monkeypatch) -> None:
    """B2-02 follow-up (TEST-MODEL-08B): provider returns `model` on a
    usage-only chunk (choices=[]). It is a real provider-returned fact and
    must be captured — the old parser only looked inside choices-bearing
    chunks, so actual_model was wrongly None."""
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    monkeypatch.setattr(settings, "llm_model", "deepseek-chat")
    fake = _FakeStreamClient([
        # content chunk — NO model field
        'data: {"choices": [{"delta": {"content": "{\\"ok\\":1}"}}]}',
        # usage-only chunk — empty choices but the provider reports its model
        'data: {"choices": [], "model": "deepseek-flash", '
        '"usage": {"prompt_tokens": 123, "completion_tokens": 45}}',
        "data: [DONE]",
    ])
    monkeypatch.setattr(llm_client_module.httpx, "Client", fake)
    client = LLMClient()

    pieces = list(client.chat_stream([{"role": "user", "content": "hi"}]))
    result = pieces[-1]
    assert not isinstance(result, str)
    assert result.requested_model == "deepseek-chat"
    assert result.actual_model == "deepseek-flash"
    # legacy field mirrors the provider-returned model once observed
    assert result.model == "deepseek-flash"
    assert result.prompt_tokens == 123
    assert result.completion_tokens == 45


def test_model_08c_stream_no_model_anywhere_stays_null(monkeypatch) -> None:
    """B2-02 follow-up (TEST-MODEL-08C): if NO chunk carries a model field,
    actual_model must stay None — never a fallback to the requested model."""
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    monkeypatch.setattr(settings, "llm_model", "deepseek-chat")
    fake = _FakeStreamClient([
        'data: {"choices": [{"delta": {"content": "{\\"ok\\":1}"}}]}',
        'data: {"choices": [], "usage": {"prompt_tokens": 123, "completion_tokens": 45}}',
        "data: [DONE]",
    ])
    monkeypatch.setattr(llm_client_module.httpx, "Client", fake)
    client = LLMClient()

    pieces = list(client.chat_stream([{"role": "user", "content": "hi"}]))
    result = pieces[-1]
    assert not isinstance(result, str)
    assert result.requested_model == "deepseek-chat"
    assert result.actual_model is None
    # legacy model keeps the requested fallback when no provider model appears
    assert result.model == "deepseek-chat"
    assert result.prompt_tokens == 123
    assert result.completion_tokens == 45


def test_model_08d_stream_last_observed_model_wins(monkeypatch) -> None:
    """B2-02 follow-up: when different chunks carry different provider models,
    the final ChatResult records the LAST provider-observed model (A → B)."""
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    monkeypatch.setattr(settings, "llm_model", "deepseek-chat")
    fake = _FakeStreamClient([
        'data: {"choices": [{"delta": {"content": "a"}}], "model": "provider-model-A"}',
        'data: {"choices": [], "model": "provider-model-B", '
        '"usage": {"prompt_tokens": 10, "completion_tokens": 2}}',
        "data: [DONE]",
    ])
    monkeypatch.setattr(llm_client_module.httpx, "Client", fake)
    client = LLMClient()

    pieces = list(client.chat_stream([{"role": "user", "content": "hi"}]))
    result = pieces[-1]
    assert not isinstance(result, str)
    assert result.requested_model == "deepseek-chat"
    assert result.actual_model == "provider-model-B"
    assert result.model == "provider-model-B"


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))

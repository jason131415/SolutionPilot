"""HTTP Provider double with a conservative simulated output-token ceiling.

Unlike contract-only fakes, it never returns a complete over-limit body with
finish_reason=stop. This is a test accounting model, not Provider tokenization.
"""

import json

import httpx

from app.agents.base_agent import _JSON_CONTINUATION_PROMPT, estimate_tokens


def units(text):
    return estimate_tokens(text) + 1  # Round the ASCII remainder conservatively.


class CapacityProvider:
    def __init__(self, initial, repaired=None, *, actual_model="offline-response"):
        self.initial = initial
        self.repaired = initial if repaired is None else repaired
        self.actual_model = actual_model
        self.records = []

    def install(self, monkeypatch):
        def send(_transport, request):
            return self.send(request)

        monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)

    def send(self, request):
        payload = json.loads(request.content)
        messages = payload["messages"]
        document_continuation = messages[-1]["content"].startswith("你上一条输出因长度限制被截断了。")
        continuing = messages[-1]["content"] == _JSON_CONTINUATION_PROMPT or document_continuation
        base = messages[:-2] if continuing else messages
        prior = messages[-2]["content"] if continuing else ""
        repair = len(base) >= 4 and base[-2]["role"] == "assistant"
        reply = self.repaired if repair else self.initial
        value = reply(base) if callable(reply) else reply
        body = (
            value
            if isinstance(value, str)
            else json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        )
        assert body.startswith(prior), "continuation must preserve the exact partial response"
        remaining = body[len(prior) :]
        limit = payload["max_tokens"]
        low, high = 0, len(remaining)
        while low < high:
            middle = (low + high + 1) // 2
            if units(remaining[:middle]) <= limit:
                low = middle
            else:
                high = middle - 1
        # 文档生成器以完整行拼接；模拟文档按行边界截断，避免伪造字节连续性。
        if document_continuation or (isinstance(value, str) and body.startswith("# ")):
            boundary = remaining.rfind("\n", 0, low) + 1
            if low < len(remaining) and boundary:
                low = boundary
        piece = remaining[:low]
        assert piece and units(piece) <= limit
        finish = "stop" if low == len(remaining) else "length"
        purpose = "continuation" if continuing else "schema_repair" if repair else "initial"
        self.records.append(
            {
                "purpose": purpose,
                "max_tokens": limit,
                "finish_reason": finish,
                "response_units": units(piece),
                "messages": messages,
            }
        )
        prompt = units(json.dumps(messages, ensure_ascii=False))
        return httpx.Response(
            200,
            json={
                "model": self.actual_model,
                "usage": {
                    "prompt_tokens": prompt,
                    "completion_tokens": units(piece),
                    "total_tokens": prompt + units(piece),
                },
                "choices": [{"index": 0, "message": {"content": piece}, "finish_reason": finish}],
            },
        )

"""Deterministic FakeLLMClient for tests and CI (RC2).

Why this class exists
---------------------
The Golden Path regression suite (Playwright E2E in GitHub Actions) must never
touch a real paid LLM: no API key, no cost, no provider latency or output
randomness. The existing architecture already degrades to deterministic rule
engines when ``LLM_API_KEY`` is empty, but that skips the LLM layer entirely.
``FakeLLMClient`` sits *inside* the LLM layer: agents take their normal LLM
code path (schema validation, persistence, audit records) while the client
returns fixed, schema-valid output with no network call.

Safety guarantees (RC2 requirement 6)
-------------------------------------
1. Default off: selection is opt-in via ``LLM_PROVIDER=fake`` (default "").
2. Production cannot enable it: ``get_llm_client()`` and
   ``validate_production_settings`` both fail fast unless ``APP_ENV=test``.
3. Test/CI only: the same APP_ENV=test gate.
4. Accepts no real key: it never reads ``LLM_API_KEY``; ``api_key`` is "".
5. Fixed deterministic content: every call returns the same bytes.
6. Output satisfies the real Pydantic output schemas of the agents.
7. Production ``LLMClient`` behavior is untouched (factory returns the real
   client unless the fake is explicitly selected).
8. It has its own test suite (tests/test_fake_llm.py).

Dispatch by explicit task type
------------------------------
The fake must not sniff for keywords in the user content (e.g.
``if "需求" in prompt``). Instead it dispatches on the *system prompt
identity*: agents load their prompt by ``prompt_version`` and send it as
``messages[0]``, whose first line is a stable per-agent marker (the prompt
file's title line). Matching that marker is dispatch by prompt_version /
explicit task type. Unsupported markers raise loudly instead of returning
plausible-looking garbage.
"""
from __future__ import annotations

import json
import re

from app.ai.llm_client import ChatResult, LLMClient, LLMError


# Module-level so the wire-audit helper below can use it without forward-
# referencing the class attribute.
FAKE_MODEL = "fake-llm-test"


def _fake_record(messages: list[dict], *, stream: bool) -> None:
    """Emit the wire-audit record the real client would emit.

    IC-01: without this, intake could not be proven under LLM_PROVIDER=fake,
    i.e. in exactly the environment that carries the automated regression.
    The payload shape mirrors `LLMClient.chat` so the recorded digest is
    computed over the same structure.
    """
    from app.ai.wire_audit import record_wire
    from app.core.config import get_settings

    if not get_settings().wire_audit_enabled:
        return
    record_wire(
        {
            "model": FAKE_MODEL,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": 2048,
            "stream": stream,
        },
        stream=stream,
    )

# First line of each prompt file = stable per-agent identity (prompt_version).
_PROMPT_MARKER_REQUIREMENT = "# Requirement Agent"
_PROMPT_MARKER_REQUIREMENT_DEDUPE = "# 需求提取语义去重"
_PROMPT_MARKER_SOLUTION = "# Solution Architect Agent"
_PROMPT_MARKER_DOCUMENT = "# SolutionPilot"
_PROMPT_MARKER_CLARIFICATION = "# Clarification Agent"
_PROMPT_MARKER_CLARIFICATION_DEDUPE = "# 澄清问题语义去重"
_PROMPT_MARKER_REVIEW = "# Solution Reviewer Agent"
# B2-R4 Final Proof Contract C-01: digest/rollup runs have their own agents
# (context-digest/v1, context-rollup/v1) with a real ContextDigest Schema; the
# fake must answer them through the REAL agent path with standard digest JSON.
_PROMPT_MARKER_CONTEXT_DIGEST = "# Solution Context Digest Agent"
_PROMPT_MARKER_CONTEXT_ROLLUP = "# Solution Context Rollup Agent"

# Fixed, schema-valid outputs -------------------------------------------------

_REQUIREMENT_OUTPUT: dict = {
    "requirements": [
        {
            "title": "多仓库库存管理",
            "category": "functional",
            "priority": "P0",
            "description": "支持多个仓库的独立库存台账与统一管理",
            "confidence": 0.95,
        },
        {
            "title": "角色权限控制",
            "category": "security",
            "priority": "P1",
            "description": "按角色控制功能访问与数据范围",
            "confidence": 0.9,
        },
        {
            "title": "低库存预警",
            "category": "functional",
            "priority": "P1",
            "description": "每日低库存告警通知",
            "confidence": 0.9,
        },
    ]
}

_SOLUTION_OUTPUT: dict = {
    "business_goal": "提供轻量级、可扩展的库存管理系统",
    "design_principles": ["模块化设计", "权限最小化"],
    "solution_overview": "构建前后端分离的库存管理系统，支持多仓库与角色权限。",
    "key_integrations": [
        {
            "name": "企业微信通知",
            "purpose": "低库存预警推送",
            # RC4-B1 C1: the fake must exercise the real scope contract. The
            # link uses the RQ code the deterministic code assignment gives the
            # first extracted requirement; the solution agent maps it to the
            # real UUID and demotes the item to pending_confirmation if it
            # cannot — exactly what a real (wrong) model output would go through.
            "scope": "delivery_scope",
            "related_requirement_ids": ["RQ-003"],
        },
    ],
    "security_approach": "基于角色的访问控制与操作审计日志",
    "deployment_approach": "Docker 容器化部署",
    "ai_approach": "基于规则的每日低库存扫描与预警",
    "key_assumptions": ["客户具备基础运维能力"],
    "open_decisions": [],
    "components": [
        {
            "name": "库存服务",
            "type": "backend",
            "description": "库存核心业务逻辑",
            "responsibility": "库存台账与出入库管理",
            "technology": "FastAPI",
            "capabilities": ["多仓库管理", "出入库流水"],
            "related_requirement_ids": [],
        },
        {
            "name": "权限中心",
            "type": "security",
            "description": "RBAC 权限模型",
            "responsibility": "用户角色与权限校验",
            "technology": "JWT",
            "capabilities": ["角色权限控制"],
            "related_requirement_ids": [],
        },
        {
            "name": "预警任务",
            "type": "backend",
            "description": "每日低库存扫描与通知",
            "responsibility": "低库存告警",
            "technology": "APScheduler",
            "capabilities": ["低库存预警"],
            "related_requirement_ids": [],
        },
    ],
}

_CLARIFICATION_OUTPUT: dict = {
    "clarifications": [
        {
            "title": "确认仓库数量",
            "question": "初期需要接入几个仓库？",
            "why": "影响多仓库模块的初始设计规模",
            "priority": "high",
        }
    ]
}

_REVIEW_OUTPUT: dict = {
    "overall_score": 80.0,
    # RC4-B1 P1-2: the review schema now requires the three axes, so the fake
    # must satisfy the real schema (its whole contract is "valid output through
    # the real code path").
    "scores": {
        "requirement_coverage": 80,
        "security": 70,
        "delivery_feasibility": 75,
    },
    "findings": [
        {
            "severity": "medium",
            "category": "设计",
            "title": "建议补充数据备份方案",
            "description": "当前方案未定义数据备份与恢复策略",
            "recommendation": "补充备份与恢复设计",
        }
    ],
}

_DOCUMENT_CONTENT = (
    "# 库存管理系统需求分析报告（RC2 测试生成）\n"
    "\n"
    "本文档由确定性 Fake LLM 生成，仅用于自动化回归测试。\n"
    "\n"
    "## 1. 背景\n"
    "客户需要一套轻量级库存管理系统。\n"
    "\n"
    "## 2. 功能需求\n"
    "- 多仓库库存管理\n"
    "- 角色权限控制\n"
    "- 每日低库存预警\n"
    "\n"
    "## 3. 约束\n"
    "- 轻量级、低成本、可扩展\n"
)


def _system_first_line(messages: list[dict]) -> str:
    for message in messages or []:
        if message.get("role") == "system" and message.get("content"):
            content = str(message["content"])
            return content.strip().splitlines()[0] if content.strip() else ""
    return ""


def _detect_kind(messages: list[dict]) -> str:
    """Map the system prompt's first line to a deterministic response kind.

    Raises LLMError for unknown prompts: a future Golden Path step that hits
    an unsupported agent must fail loudly, never silently receive fake data.
    """
    first_line = _system_first_line(messages)
    if first_line.startswith(_PROMPT_MARKER_REQUIREMENT):
        return "requirement"
    if first_line.startswith(_PROMPT_MARKER_REQUIREMENT_DEDUPE):
        return "requirement_dedupe"
    if first_line.startswith(_PROMPT_MARKER_SOLUTION):
        return "solution"
    if first_line.startswith(_PROMPT_MARKER_DOCUMENT):
        return "document"
    if first_line.startswith(_PROMPT_MARKER_CLARIFICATION):
        return "clarification"
    if first_line.startswith(_PROMPT_MARKER_CLARIFICATION_DEDUPE):
        return "clarification_dedupe"
    if first_line.startswith(_PROMPT_MARKER_REVIEW):
        return "review"
    if first_line.startswith(_PROMPT_MARKER_CONTEXT_DIGEST):
        return "context_digest"
    if first_line.startswith(_PROMPT_MARKER_CONTEXT_ROLLUP):
        return "context_rollup"
    raise LLMError(
        f"FakeLLM: unsupported prompt (first line: {first_line[:80]!r}). "
        "Add a deterministic response for this prompt_version or do not use "
        "LLM_PROVIDER=fake for this flow.",
        retryable=False,
    )


# Fixed substantive digest body shared by every fake digest/rollup answer. It
# is deliberately content-stable (RC2 safety guarantee 5) yet long enough to
# satisfy the substantive-digest guard (~24 residual words).
_DIGEST_BODY = (
    "本分段材料完整描述了安全与合规整改、SLA 响应时限、团队规模与资质、集成边界、"
    "数据迁移与备份、算力集群与容器部署、大模型推理与知识库以及信创国产化等关键"
    "约束；分段处理已验证原文完整进入上下文。所有量化指标与交付承诺需在全局方案"
    "中保留，任何尚未确认的集成对象或实施参数均以待确认方式记录，不得改写为已"
    "确定承诺，不得编造原文未出现的事实。"
)


def _user_text(messages: list[dict]) -> str:
    for message in messages or []:
        if message.get("role") == "user" and message.get("content"):
            return str(message["content"])
    return ""


def _fake_digest_reply(messages: list[dict]) -> str:
    """Standard ContextDigest JSON for a digest request (C-01).

    The reply echoes the segment anchor and returns a substantive digest /
    constraints / open_points structure — exactly what the real
    ``ContextDigestAgent`` schema expects, so it must pass the REAL BaseAgent
    validation path (no arbitrary dict, no schema bypass).
    """
    text = _user_text(messages)
    match = re.search(r"@@SEGMENT:[^@\s]+@@", text)
    anchor = match.group(0) if match else "@@SEGMENT:unknown@@"
    return json.dumps({
        "digest": f"{anchor} {_DIGEST_BODY}",
        "constraints": [
            "原文中出现的量化约束（人数/时限/等级/金额/性能指标）必须在全局方案中保留",
            "尚未确认的集成对象与实施参数不得写成已确定承诺",
        ],
        "open_points": ["集成协议版本与测试账号待客户确认"],
    }, ensure_ascii=False)


def _fake_rollup_reply(messages: list[dict]) -> str:
    """Standard ContextDigest JSON for a rollup request (C-01).

    The reply keeps EVERY child segment anchor and a substantive merged body —
    matching the context-rollup prompt contract (no child digest may be lost).
    """
    text = _user_text(messages)
    rollup_match = re.search(r"@@ROLLUP:[^@\s]+@@", text)
    rollup_anchor = rollup_match.group(0) if rollup_match else "@@ROLLUP:unknown@@"
    child_anchors = re.findall(r"@@SEGMENT:[^@\s]+@@", text)
    merged = "；".join(child_anchors) if child_anchors else "（无子分段）"
    # Merge every child conclusion text so the rollup provably carries the
    # substance of all children, not just their anchors (nothing lost).
    child_bodies: list[str] = []
    current_anchor: str | None = None
    for line in (text or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        anchor_match = re.fullmatch(r"(@@SEGMENT:[^@\s]+@@)", stripped)
        if anchor_match:
            current_anchor = anchor_match.group(1)
            continue
        if current_anchor is not None:
            child_bodies.append(f"{current_anchor} {stripped}")
    merged_bodies = " ".join(child_bodies) if child_bodies else "（无子结论文本）"
    return json.dumps({
        "digest": (
            f"{rollup_anchor} 本综合覆盖以下全部分段：{merged}。"
            f"子结论合并如下：{merged_bodies}。{_DIGEST_BODY}"
        ),
        "constraints": [
            "全部子分段的关键约束在本综合中保留且去重",
            "尚未确认事项不得写成已确定承诺",
        ],
        "open_points": ["分段间待确认事项已合并去重"],
    }, ensure_ascii=False)


def _user_payload(messages: list[dict]) -> dict:
    """Parse the user message JSON payload (used by the dedupe kinds)."""
    for message in messages or []:
        if message.get("role") == "user" and message.get("content"):
            content = str(message["content"])
            try:
                value = json.loads(content)
                if isinstance(value, dict):
                    return value
            except json.JSONDecodeError:
                continue
    return {}


class FakeLLMClient(LLMClient):
    """Network-free LLM stand-in returning fixed, schema-valid output.

    Subclasses LLMClient so every caller works unchanged; overrides the three
    call surfaces (`chat`, `chat_json`, `chat_stream`) and `configured` so
    agents take their real LLM code path (persistence, audit, schema checks)
    against deterministic content. `model` is a distinct marker so audit
    trails clearly identify fake-generated runs.
    """

    MODEL = FAKE_MODEL

    def __init__(self) -> None:
        # Deliberately does NOT call super().__init__: the fake must never read
        # LLM_API_KEY / provider URLs. A real key configured in the environment
        # stays unused and unlogged.
        self.base_url = ""
        self.api_key = ""
        self.model = self.MODEL
        self.timeout = 0.0

    @property
    def configured(self) -> bool:
        return True

    # -- rendering -----------------------------------------------------------

    def _render(self, messages: list[dict]) -> str:
        kind = _detect_kind(messages)
        from app.ai.fake_business import reply
        business = reply(kind, messages)
        if business is not None:
            return business
        if kind == "requirement":
            return json.dumps(_REQUIREMENT_OUTPUT, ensure_ascii=False)
        if kind == "solution":
            return json.dumps(_SOLUTION_OUTPUT, ensure_ascii=False)
        if kind == "clarification":
            return json.dumps(_CLARIFICATION_OUTPUT, ensure_ascii=False)
        if kind == "review":
            return json.dumps(_REVIEW_OUTPUT, ensure_ascii=False)
        if kind == "requirement_dedupe" or kind == "clarification_dedupe":
            payload = _user_payload(messages)
            new_items = payload.get("new") or []
            keep = list(range(len(new_items)))
            return json.dumps({"keep": keep})
        if kind == "document":
            return _DOCUMENT_CONTENT
        if kind == "context_digest":
            return _fake_digest_reply(messages)
        if kind == "context_rollup":
            return _fake_rollup_reply(messages)
        raise LLMError(f"FakeLLM: unsupported kind {kind!r}", retryable=False)

    # -- LLMClient call surfaces ----------------------------------------------

    def chat(
        self,
        messages: list[dict],
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> ChatResult:
        # IC-01: the fake is a stand-in for the transport, so it must emit the
        # same wire record the real client does. Otherwise every intake proof
        # would be unverifiable under LLM_PROVIDER=fake, which is precisely the
        # environment used for the whole automated regression.
        _fake_record(messages, stream=False)
        content = self._render(messages)
        return ChatResult(
            content=content,
            model=self.model,
            requested_model=self.model,
            actual_model=self.model,
            prompt_tokens=0,
            completion_tokens=len(content),
            latency_ms=0,
            finish_reason="stop",
        )

    def chat_json(
        self,
        messages: list[dict],
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> tuple[ChatResult, dict | list]:
        _fake_record(messages, stream=False)
        content = self._render(messages)
        result = ChatResult(
            content=content,
            model=self.model,
            requested_model=self.model,
            actual_model=self.model,
            prompt_tokens=0,
            completion_tokens=len(content),
            latency_ms=0,
            finish_reason="stop",
        )
        return result, self.parse_json_reply(result.content)

    def chat_stream(
        self,
        messages: list[dict],
        temperature: float = 0.2,
        max_tokens: int = 2048,
        is_cancelled=None,
    ):
        # IC-01: same wire record as the streaming real path (see `chat`).
        _fake_record(messages, stream=True)
        content = self._render(messages)
        yield content
        yield ChatResult(
            content=content,
            model=self.model,
            requested_model=self.model,
            actual_model=self.model,
            prompt_tokens=0,
            completion_tokens=len(content),
            latency_ms=0,
            finish_reason="stop",
        )

# -*- coding: utf-8 -*-
"""Shared LLM **Provider** stand-in for the B2-R4 suites (Final Proof Contract
C-01 / C-02 / C-03).

CAPACITY LIMITATION: this contract double returns complete bodies with stop;
it does not simulate max_tokens. Capacity/readiness tests must wrap its renderer
with capacity_provider.CapacityProvider or use recorded terminal evidence.

TEST-DOUBLE CLASSIFICATION (集中验收要求):
``FakeProvider`` and its variants subclass the REAL ``LLMClient`` and are ONLY
**Provider doubles**: they return deterministic JSON *text* from the provider
boundary. Every agent — ``SolutionAgent``, ``ContextDigestAgent``,
``ContextRollupAgent`` — runs its REAL code path: real BaseAgent prompt
budget, real repair/retry loop, real wire-audit persistence, real Pydantic
output-schema validation. No arbitrary dict is ever returned through a
bypassed ``run_llm``.

The failure variants inject faults at the PROVIDER boundary (raising
``LLMError``, returning empty or foreign-shaped JSON), which the real agent
path must detect, retry and/or fail on — exactly the C-01 contract.
"""
from __future__ import annotations

import json
import re

from app.ai.fake_llm import (
    ChatResult,
    LLMError,
    FakeLLMClient,
    _detect_kind,
    _fake_digest_reply,
    _fake_record,
    _fake_rollup_reply,
    _user_text,
)
from app.core.config import get_settings

# ---------------------------------------------------------------------------
# task-form markers (same wording the runner emits, see solution_batch_runner)
# ---------------------------------------------------------------------------

BATCH_HEADER_MARKER = "以下为本批次需要完整处理的需求全文"
SYNTHESIS_FORM_MARKER = "[输入形态] 全局综合"


def _batch_codes(text: str) -> list[str]:
    """Extract the batch requirement codes from the runner's batch context."""
    codes: list[str] = []
    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("RQ-"):
            code = stripped.split("｜", 1)[0].strip()
            if code:
                codes.append(code)
    return codes


def _task_tag(text: str) -> str:
    """A stable per-batch tag for component naming (unique per batch)."""
    codes = _batch_codes(text)
    if codes:
        return "-".join(codes[:3])
    return "batch"


class FakeProvider(FakeLLMClient):
    """Provider double that links batch outputs to REAL requirements (by their
    RQ codes) and restates the batch text, so the closed loop can legitimately
    reach FULL through the REAL backend path."""

    def __init__(
        self,
        *,
        link_requirements: bool = True,
        restate_facts: bool = True,
        emit_components: bool = True,
        empty_output: bool = False,
        digest_shape_ok: bool = True,
        fail_at: int | None = None,
        fail_with: Exception | None = None,
        code_only: bool = False,
        shell_components: bool = False,
    ) -> None:
        super().__init__()
        self.link_requirements = link_requirements
        self.restate_facts = restate_facts
        self.emit_components = emit_components
        self.empty_output = empty_output
        self.digest_shape_ok = digest_shape_ok
        self.fail_at = fail_at
        self.fail_with = fail_with
        self.code_only = code_only
        self.shell_components = shell_components
        self.calls = 0

    # -- call surface (real client shape, with fault injection) ---------------

    def _guard(self) -> None:
        self.calls += 1
        if self.fail_at is not None and self.calls >= self.fail_at:
            raise (
                self.fail_with
                or LLMError(
                    "FakeProvider: injected failure", retryable=False,
                )
            )

    def chat(self, messages, temperature: float = 0.2, max_tokens: int = 2048):
        # Continuation entry (BaseAgent._call_json_with_continuation) — same
        # wire recording and deterministic render as the JSON entry.
        self._guard()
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
        self, messages, temperature: float = 0.2, max_tokens: int = 2048,
    ) -> tuple[ChatResult, dict | list]:
        # PRIMARY entry used by BaseAgent for every JSON operation — the fault
        # injection lives here so a failing provider exercises the REAL agent
        # repair/retry path.
        self._guard()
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
        return result, self.parse_json_reply(content)

    def _render(self, messages: list[dict]) -> str:
        kind = _detect_kind(messages)
        if kind in ("context_digest", "context_rollup"):
            return self._context_reply(kind, messages)
        if kind == "solution":
            return self._solution_reply(messages)
        return super()._render(messages)

    # -- context digest / rollup replies (C-01: real Schema path) -------------

    def _context_reply(self, kind: str, messages: list[dict]) -> str:
        if not self.digest_shape_ok:
            # A foreign (SolutionPlan-shaped) body: the REAL ContextDigest
            # schema validation must reject it and drive the repair loop.
            return json.dumps({"business_goal": "wrong shape for a ContextDigest"})
        if self.empty_output:
            return json.dumps({})
        if kind == "context_digest":
            return _fake_digest_reply(messages)
        return _fake_rollup_reply(messages)

    # -- solution (batch / synthesis) replies ---------------------------------

    def _solution_reply(self, messages: list[dict]) -> str:
        text = _user_text(messages)
        if SYNTHESIS_FORM_MARKER in text:
            return self._synthesis_reply(text)
        return self._batch_reply(text)

    def _batch_reply(self, text: str) -> str:
        if self.empty_output:
            # A "successful" batch with NO component and NO narrative at all.
            return json.dumps({
                "business_goal": "", "design_principles": [],
                "solution_overview": "", "key_integrations": [],
                "security_approach": "", "deployment_approach": "",
                "ai_approach": "", "key_assumptions": [],
                "open_decisions": [], "components": [],
            })
        codes = _batch_codes(text) if self.link_requirements else []
        components: list[dict] = []
        if self.emit_components and not self.code_only:
            if self.shell_components:
                # A component that links the requirements but carries no real
                # solution substance (code-only shell): description lists the
                # RQ codes and NOTHING else — no responsibility / capabilities /
                # technology / purpose fields, so substance stays below the
                # processing-proof minimum.
                components = [{
                    "name": f"空壳组件-{_task_tag(text)}",
                    "type": "org_delivery",
                    "description": "承接 " + "、".join(codes) + " 如下",
                    "related_requirement_ids": codes,
                }]
            else:
                # 组件承接的是当前批次需求，不把每次请求的全局上下文和
                # 指令再次伪装成组件责任；原始输入仍在真实wire中完整留证。
                batch_text = text
                if BATCH_HEADER_MARKER in text:
                    _, _, after_header = text.partition(BATCH_HEADER_MARKER)
                    _, separator, body = after_header.partition("\n\n")
                    if separator:
                        batch_text = body
                # Input provenance metadata is not a generated business duty.
                # Full requirement text remains unchanged on the actual wire.
                batch_text = re.sub(r"(?m)^[ \t]*source_ref=rsrc:v1:[0-9a-f]{64}[ \t]*\n?", "", batch_text)
                description = (
                    "覆盖本批次全部需求，逐条承接如下：\n" + batch_text
                    if self.restate_facts
                    else "覆盖本批次需求并给出承接。"
                )
                components = [{
                    "name": f"综合交付组件-{_task_tag(text)}",
                    "type": "org_delivery",
                    "description": description,
                    "responsibility": "逐条承接本批次需求并落实到组件。",
                    "technology": "综合交付组件（组织/团队/交付承诺）",
                    "capabilities": ["需求承接"],
                    "purpose": "承载组织与交付承诺类需求",
                    "related_requirement_ids": codes,
                }]
        if self.code_only:
            business_goal = "覆盖编号：" + "、".join(codes)
        else:
            business_goal = "建设统一政务服务平台（依据客户项目目标与招标要求）。"
        return json.dumps({
            "business_goal": business_goal,
            "design_principles": ["模块化设计", "权限最小化", "安全合规优先"],
            "solution_overview": (
                "本方案围绕客户私有化部署要求，构建前后端分离的政务服务平台。"
            ),
            "key_integrations": [{
                "name": "统一身份认证平台",
                "purpose": "SSO 单点登录对接",
                "scope": "delivery_scope",
                "related_requirement_ids": [],
            }],
            "security_approach": "等保三级安全体系：权限、审计、数据加密与脱敏。",
            "deployment_approach": (
                "私有化部署，资源实际物理位置以客户确认结果为准（客户尚未确认）。"
            ),
            "ai_approach": "不适用（N/A）：未识别到 AI 能力需求。",
            "key_assumptions": ["客户具备基础运维能力"],
            "open_decisions": ["资源实际物理位置待客户确认"],
            "components": components,
        }, ensure_ascii=False)

    def _synthesis_reply(self, text: str) -> str:
        return json.dumps({
            "business_goal": "建设统一的政务服务平台（依据客户项目目标与招标要求）。",
            "design_principles": ["模块化设计", "权限最小化", "安全合规优先"],
            "solution_overview": (
                "本方案围绕客户私有化部署要求，构建前后端分离的政务服务平台，"
                "并覆盖团队、SLA、等保与信创要求。"
            ),
            "key_integrations": [{
                "name": "统一身份认证平台",
                "purpose": "SSO 单点登录对接",
                "scope": "delivery_scope",
                "related_requirement_ids": [],
            }],
            "security_approach": "等保三级安全体系：权限、审计、数据加密与脱敏。",
            "deployment_approach": (
                "私有化部署，资源实际物理位置以客户确认结果为准（客户尚未确认）。"
            ),
            "ai_approach": "不适用（N/A）：未识别到 AI 能力需求。",
            "key_assumptions": ["客户具备基础运维能力"],
            "open_decisions": ["资源实际物理位置待客户确认"],
            "components": [],
        }, ensure_ascii=False)


# ---------------------------------------------------------------------------
# harness helpers
# ---------------------------------------------------------------------------


def enable_grouped(monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "solution_grouped_generation", True)
    monkeypatch.setattr(settings, "solution_generation_strategy", "grouped")
    monkeypatch.setattr(settings, "llm_provider", "fake")
    monkeypatch.setattr(settings, "app_env", "test")


def use_provider(monkeypatch, provider: FakeLLMClient) -> None:
    """Route every agent's LLM client to THIS provider instance."""
    import app.agents.base_agent as base_agent_mod

    monkeypatch.setattr(base_agent_mod, "get_llm_client", lambda: provider)

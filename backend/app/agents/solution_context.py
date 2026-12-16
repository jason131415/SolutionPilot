"""Structured, budgeted, auditable Solution context (R2-SOL-01).

Why this exists
---------------
``run_solution_agent`` used to concatenate the whole project into ONE flat
string (project goal -> customer inputs -> requirements with real UUIDs ->
clarifications -> risks -> existing components) and hand it to
``BaseAgent._fit_prompt``, which trims by **string prefix** when the configured
token budget is exceeded. On a large project the cut lands inside the customer
inputs or the requirement list, so the *tail* requirements — together with the
database real UUIDs the LLM must reference — silently disappear. The LLM then
cannot generate ``related_requirement_ids`` for them, and a partial view is
handed down as if it were the whole picture.

What this module does
---------------------
It keeps the generic budget mechanism (``BaseAgent._fit_prompt``) untouched —
that stays the safety net for every other agent — and instead builds a Solution
context that is already fitted:

* **Requirement identity is mandatory and position-independent.** Every
  current-project requirement appears as a compact entry (RQ code + title).
  Codes are deterministically mapped to the project's real UUIDs *server-side*
  before persistence, so identity can never be lost to a prefix cut.
* **Sections get explicit budget shares** (goal, customer inputs, requirements,
  clarifications, risks, existing components). When the full v1 context fits,
  mode is ``full`` and the text is byte-identical to the pre-R2-SOL-01 flat
  context (no behavioral change for ordinary projects).
* **Anything compressed is recorded, never silent.** Mode ``structured``
  appends a ``[上下文覆盖说明]`` block to the prompt itself and returns a
  manifest that ``run_solution_agent`` persists next to the provider output, so
  a partial view can never be mistaken for full coverage. No batched processing
  is performed; ``batched`` is always ``False`` and the note says so.
* **Fails closed.** If the budget cannot even hold the mandatory minimum
  (goal + the complete requirement identity index), the builder raises 500
  before any provider call — it never quietly drops identities or important
  customer constraints.

The manifest is audit metadata (same convention as
:mod:`app.agents.review_context`), never customer evidence.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from fastapi import HTTPException

from app.agents.base_agent import estimate_tokens
from app.core.config import get_settings
from app.services.requirement_sources import source_reference_line

STRATEGY = "solution-context/v1"

# Headroom kept under the configured budget. The schema-repair pass replays the
# same trimmed context plus the previous (up to 1200-char) reply and a bounded
# repair instruction, so the full wire request stays inside the model window
# even though _fit_prompt only bounds the user half. Mirrors
# review_context.SAFETY_MARGIN (which reserves 5120 for its bigger repair).
SAFETY_MARGIN = 4096

# Compact requirement entries cap the title so the identity index stays bounded
# even with hundreds of requirements (852 in the R2-SOL-01 stress scenario).
COMPACT_TITLE_LIMIT = 40

# Floor for the per-input character cap: a short input is never truncated to 0.
MIN_INPUT_CAP_CHARS = 64

# Reserved for the fixed-shape coverage note inside a structured context
# (counts plus at most five clipped-input titles, so its cost is bounded).
NOTE_BUDGET = 768

# R2-SOL-01 Repair F6: 标题长度上限。coverage note 会列出最多五个被截断材料的
# 标题，结构化模式下的输入行也内嵌标题；不设上限时极端长标题可耗尽 NOTE_BUDGET
# 或使装配后的上下文超预算（500）。只截断超过上限的标题（追加 …）：正常标题与
# 完整客户材料在数据库中的保留不受影响，截断行为可预测且不暴露多余客户原文。
COVERAGE_TITLE_LIMIT = 40

_CLIP_SUFFIX = "…"

# The coverage note is fixed-shape (counts only, no unbounded item lists), so
# its token cost is bounded and can be reserved before the requirement-detail
# upgrade pass.
_STRUCTURED_NOTE = "[上下文覆盖说明]（非客户事实，仅说明本上下文内容范围；模型不得把未看到的内容当作已处理）"


@dataclass
class SolutionContext:
    """Fitted Solution context plus its audit manifest.

    ``text`` is the exact user-content that goes on the wire; ``manifest`` is
    structured audit metadata persisted next to the AgentRun output when the
    context had to be compressed (mode == "structured").
    """

    text: str
    manifest: dict[str, Any] = field(default_factory=dict)


def _clip(value: Any, limit: int) -> str:
    text = str(value or "")
    return text if len(text) <= limit else text[:limit] + _CLIP_SUFFIX


def _v(value: Any, key: str, default: Any = None) -> Any:
    """Attr-or-dict accessor so tests can pass ORM rows or SimpleNamespace."""
    return value.get(key, default) if isinstance(value, dict) else getattr(value, key, default)


def _requirement_full_line(r: Any) -> str:
    line = (
        f"- {_v(r, 'code')} {_v(r, 'title')}"
        f"（状态:{_v(r, 'status')} / 分类:{_v(r, 'category')} / "
        f"优先级:{_v(r, 'priority')} / id:{_v(r, 'id')}）"
    )
    if _v(r, "description", None):
        line += f"\n  描述：{_v(r, 'description')}"
    return line


def _requirement_compact_line(r: Any) -> str:
    return f"- {_v(r, 'code')} {_clip(_v(r, 'title', ''), COMPACT_TITLE_LIMIT)}"


def _input_line(i: Any, cap: int | None = None, title_limit: int | None = None) -> str:
    title = str(_v(i, "title", "") or "")
    if title_limit is not None:
        title = _clip(title, title_limit)
    content = str(_v(i, "content", "") or "")
    if cap is not None and len(content) > cap:
        content = content[:cap] + _CLIP_SUFFIX
    return f"- [{title}] {content}"


def _full_manifest(budget: int, system_tokens: int, capacity: int, sent_tokens: int,
                   req_codes: list[str], n_inputs: int, n_clar: int, n_risks: int,
                   n_comps: int) -> dict[str, Any]:
    return {
        "strategy": STRATEGY,
        "mode": "full",
        "budget_tokens": budget,
        "system_estimated_tokens": system_tokens,
        "capacity_tokens": capacity,
        "safety_margin_tokens": SAFETY_MARGIN,
        "sent_estimated_tokens": sent_tokens,
        "batched": False,
        "truncated_by_base_agent": False,
        # R2-SOL-01 Repair F3: 逐需求上下文展示状态。full 模式每条需求都以完整
        # 条目进入模型，故全部在 full 列表中、compact 列表为空。列表与本次实际
        # 发送的 LLM 上下文一一对应。
        "full_requirement_codes": list(req_codes),
        "compact_requirement_codes": [],
        "sections": {
            "requirements": {"total": len(req_codes), "full": len(req_codes), "compact": 0, "status": "FULL"},
            "inputs": {"total": n_inputs, "included": n_inputs, "clipped": 0, "status": "FULL"},
            "clarifications": {"total": n_clar, "included": n_clar, "omitted": 0, "status": "FULL"},
            "risks": {"total": n_risks, "included": n_risks, "omitted": 0, "status": "FULL"},
            "components": {"total": n_comps, "included": n_comps, "omitted": 0, "status": "FULL"},
        },
    }


def _greedy_include(candidates: list[str], header: str, remaining: int) -> tuple[list[str], int]:
    """Include candidate lines greedily (order-preserving) within ``remaining``.

    Returns ``(included_lines, omitted_count)``. The header is only spent when
    at least one line is included, so an empty section costs nothing; a section
    whose header alone cannot fit is omitted wholesale and fully counted as
    omitted (disclosed by the coverage note), never partially hidden.

    Each line is measured with its leading ``"\\n"`` because the joined block
    contains one separator per line and ``estimate_tokens`` charges ~1/4 token
    per ASCII separator — omitting them leaks ~N/4 tokens for an N-line
    section and can push the assembled context over capacity.
    """
    included: list[str] = []
    omitted = 0
    if not candidates:
        return included, omitted
    header_cost = estimate_tokens(header + "\n")
    if header_cost > remaining:
        return [], len(candidates)
    spent = header_cost
    for line in candidates:
        cost = estimate_tokens("\n" + line)
        if spent + cost <= remaining:
            included.append(line)
            spent += cost
        else:
            omitted += 1
    if not included:
        # Nothing fit: do not emit a heading with zero rows.
        return [], len(candidates)
    return included, omitted


def build_solution_context(
    *,
    system_prompt: str,
    project_goals: str | None,
    inputs: list[Any],
    requirements: list[Any],
    clarifications: list[Any],
    risks: list[Any],
    existing_components: list[Any],
    max_prompt_tokens: int | None = None,
    source_references: bool = False,
) -> SolutionContext:
    """Return a budget-fitted Solution context and its audit manifest.

    ``requirements`` must be the project's requirement objects in canonical
    order (the caller's ``list_requirements`` order: priority asc, created_at
    asc); that order is deterministic and position-independent for identity.

    Raises HTTPException 500 — before any provider call — when the budget
    cannot hold the mandatory minimum (system prompt + goal + the complete
    requirement identity index). It never silently drops identities.
    """
    budget = (max_prompt_tokens if max_prompt_tokens is not None
              else get_settings().llm_max_prompt_tokens)
    system_tokens = estimate_tokens(system_prompt)
    capacity = budget - system_tokens - SAFETY_MARGIN
    if capacity <= 0:
        raise HTTPException(
            500, "Solution context budget cannot hold system prompt and safety margin"
        )

    goal_line = f"项目目标：{project_goals or '—'}"
    reqs = list(requirements)
    # R2-SOL-01 Repair F3: 需求 code 的规范序列，用于 manifest 中逐需求追溯。
    req_codes = [str(_v(r, "code", "") or "") for r in reqs]

    def full_line(requirement: Any) -> str:
        line = _requirement_full_line(requirement)
        if source_references:
            if _v(requirement, "source_quote"):
                line += f"\n  原文依据：{_v(requirement, 'source_quote')}"
            line += "\n  " + source_reference_line(requirement)
        return line

    # ---- Mode 1: the complete v1 context fits — byte-identical output -------
    full_input_header = "客户输入（完整原文，含来源）："
    full_req_header = "需求（含数据库真实 ID，组件关联必须引用）:"
    clar_header = "澄清（question → 客户答案，已答条目必须作为硬约束纳入方案）："
    risk_header = "风险（方案需逐项覆盖/缓解）："
    comp_header = "当前已有组件（命名请与之一致，仅当现有组件无法覆盖功能时才新建组件，禁止为同一功能换名新建）："

    full_lines = [goal_line, full_input_header]
    full_lines.extend(_input_line(i) for i in inputs)
    full_lines.append(full_req_header)
    full_lines.extend(full_line(r) for r in reqs)
    if clarifications:
        full_lines.append(clar_header)
        full_lines.extend(
            f"- {_v(c, 'question')}（状态:{_v(c, 'status')}，答案：{_v(c, 'answer') or '待回答'}）"
            for c in clarifications
        )
    if risks:
        full_lines.append(risk_header)
        full_lines.extend(f"- [{_v(r, 'severity')}] {_v(r, 'title')}" for r in risks)
    if existing_components:
        full_lines.append(comp_header)
        full_lines.extend(f"- {_v(c, 'name')}（id:{_v(c, 'id')}）" for c in existing_components)
    full_text = "\n".join(full_lines)
    if estimate_tokens(full_text) <= capacity:
        return SolutionContext(text=full_text, manifest=_full_manifest(
            budget, system_tokens, capacity, estimate_tokens(full_text),
            req_codes, len(inputs), len(clarifications), len(risks),
            len(existing_components),
        ))

    # ---- Mode 2: structured budget allocation --------------------------------
    # Requirement identity is mandatory: every RQ code + title must reach the
    # model, in canonical (priority, created_at) order.
    req_header = (
        f"需求（共 {len(reqs)} 条；完整条目含数据库真实 ID 与描述，紧凑条目仅含 "
        f"RQ 编号与标题，RQ 编号由服务端确定性映射为真实 UUID；组件关联必须引用"
        f"你实际看到的需求标识）:"
    )
    entries = [
        (r, _requirement_compact_line(r), full_line(r))
        for r in reqs
    ]
    input_header_structured = (
        "客户输入（标题与来源完整；内容超长时每条仅保留前 N 字，完整原文仍用于"
        "服务端授权校验）："
    ) if inputs else None

    # Structured-mode overhead must be reserved BEFORE any content allocation:
    # the coverage note (fixed-shape, NOTE_BUDGET) plus the longer section
    # headers compared with the full-mode headers. Otherwise the assembled text
    # (content + overhead) can exceed capacity even though every section fits
    # on its own. (estimate_tokens counts "\n" as 0, so joining costs nothing.)
    structured_overhead = NOTE_BUDGET
    structured_overhead += estimate_tokens(req_header) - estimate_tokens(full_req_header)
    if input_header_structured is not None:
        structured_overhead += estimate_tokens(input_header_structured) - estimate_tokens(full_input_header)

    identity_block = "\n".join(compact for _, compact, _ in entries)
    identity_cost = estimate_tokens("\n".join([req_header, identity_block]))
    remaining = capacity - estimate_tokens(goal_line) - structured_overhead
    if remaining <= 0 or identity_cost > remaining:
        raise HTTPException(
            500,
            "Solution context budget cannot hold the requirement identity index "
            "(all RQ codes and titles); reduce the requirement count or raise "
            "LLM_MAX_PROMPT_TOKENS",
        )
    remaining -= identity_cost

    # Customer inputs: full原文 first; when they do not fit, give every input
    # the same share (proportional cap) so breadth is preserved and each clipped
    # input is explicitly recorded. Full content stays in the DB for the
    # server-side deployment/integration authorization checks.
    input_lines: list[str] = []
    input_cap: int | None = None
    clipped_input_titles: list[str] = []
    if inputs:
        assert input_header_structured is not None  # set above when inputs is truthy
        header_cost = estimate_tokens(input_header_structured)
        if header_cost > remaining:
            raise HTTPException(500, "Solution context budget cannot hold the customer-input heading")
        full_input_lines = [_input_line(i) for i in inputs]
        full_input_cost = estimate_tokens("\n".join([input_header_structured, *full_input_lines]))
        if full_input_cost <= remaining:
            input_lines = full_input_lines
            remaining -= full_input_cost
        else:
            cap = max(MIN_INPUT_CAP_CHARS, (remaining - header_cost) // len(inputs))
            while cap > MIN_INPUT_CAP_CHARS:
                trial_lines = [_input_line(i, cap, COVERAGE_TITLE_LIMIT) for i in inputs]
                trial_cost = estimate_tokens("\n".join([input_header_structured, *trial_lines]))
                if trial_cost <= remaining:
                    break
                cap = max(MIN_INPUT_CAP_CHARS, int(cap * 0.8))
            input_lines = [_input_line(i, cap, COVERAGE_TITLE_LIMIT) for i in inputs]
            input_cap = cap
            clipped_input_titles = [
                str(_v(i, "title", "") or "")
                for i in inputs
                if len(str(_v(i, "content", "") or "")) > cap
            ]
            remaining -= estimate_tokens("\n".join([input_header_structured, *input_lines]))

    # Clarifications: answered entries are hard constraints -> included first.
    clar_lines: list[str] = []
    clar_omitted = 0
    if clarifications:
        ordered_clar = sorted(
            clarifications,
            key=lambda c: (
                0 if str(_v(c, "status")) == "answered" else 1,
                str(_v(c, "id", "") or ""),
            ),
        )
        clar_candidates = [
            f"- {_v(c, 'question')}（状态:{_v(c, 'status')}，答案：{_v(c, 'answer') or '待回答'}）"
            for c in ordered_clar
        ]
        clar_lines, clar_omitted = _greedy_include(clar_candidates, clar_header, remaining)
        if clar_lines:
            remaining -= estimate_tokens("\n".join([clar_header, *clar_lines]))

    # Risks: severity-ordered input list, compact lines.
    risk_lines: list[str] = []
    risk_omitted = 0
    if risks:
        risk_candidates = [f"- [{_v(r, 'severity')}] {_v(r, 'title')}" for r in risks]
        risk_lines, risk_omitted = _greedy_include(risk_candidates, risk_header, remaining)
        if risk_lines:
            remaining -= estimate_tokens("\n".join([risk_header, *risk_lines]))

    # Existing components: needed for naming/dedupe semantics.
    comp_lines: list[str] = []
    comp_omitted = 0
    if existing_components:
        comp_candidates = [f"- {_v(c, 'name')}（id:{_v(c, 'id')}）" for c in existing_components]
        comp_lines, comp_omitted = _greedy_include(comp_candidates, comp_header, remaining)
        if comp_lines:
            remaining -= estimate_tokens("\n".join([comp_header, *comp_lines]))

    # Coverage note is fixed-shape and bounded; reserve its budget before the
    # requirement-detail upgrade so the final text is guaranteed to fit.
    def _count_line(label: str, total: int, included: int, omitted: int) -> str:
        if total == 0:
            return f"- {label}：无。"
        suffix = f"，省略 {omitted} 条" if omitted else ""
        return f"- {label}：{included}/{total} 条列出{suffix}。"

    note_lines = [
        _STRUCTURED_NOTE,
        (
            f"- 需求：共 {len(reqs)} 条；完整条目 0 条（含数据库真实 ID 与描述），"
            f"紧凑条目 {len(reqs)} 条（仅 RQ 编号与标题，RQ 编号由服务端确定性映射为真实 UUID）。"
        ),
        (
            "- 只能为实际看到并理解内容的需求建立关联；紧凑条目若无法根据标题确定语义，"
            "不得强行关联，禁止编造任何未列出的标识。"
        ),
        _count_line("澄清", len(clarifications), len(clar_lines), clar_omitted),
        _count_line("风险", len(risks), len(risk_lines), risk_omitted),
        _count_line("已有组件", len(existing_components), len(comp_lines), comp_omitted),
        "- 本次为单次处理，未分批；未展示完整内容的需求不视为已被模型处理。",
    ]
    if inputs:
        if input_cap is None:
            note_lines.append(f"- 客户材料：{len(inputs)} 条全部完整列出。")
        else:
            note_lines.append(
                f"- 客户材料：{len(inputs)} 条全部列出标题，其中 {len(clipped_input_titles)} 条"
                f"内容仅保留前 {input_cap} 字（被截断材料：{'、'.join(_clip(t, COVERAGE_TITLE_LIMIT) for t in clipped_input_titles[:5])}"
                + (" 等" if len(clipped_input_titles) > 5 else "") + "）；完整原文仍用于服务端部署与集成授权校验。"
            )
    else:
        note_lines.append("- 客户材料：无。")
    note_text = "\n".join(note_lines)
    if estimate_tokens(note_text) > NOTE_BUDGET:
        raise HTTPException(500, "Solution context coverage note exceeds its reserved budget")
    # NOTE_BUDGET was already reserved inside ``structured_overhead`` above, so
    # the upgrade pass below uses whatever content budget remains after the
    # mandatory and priority sections.

    # Requirement full-detail upgrade: fill whatever budget remains by replacing
    # compact entries with the full v1 entries in canonical (priority) order.
    chosen = [compact for _, compact, _ in entries]
    full_count = 0
    full_indices: list[int] = []
    if remaining > 0:
        for idx, (_, compact, full) in enumerate(entries):
            delta = estimate_tokens(full) - estimate_tokens(compact)
            if delta <= remaining:
                chosen[idx] = full
                full_count += 1
                full_indices.append(idx)
                remaining -= delta

    # R2-SOL-01 Repair F3: 每条需求恰好属于一种展示状态（full / compact），
    # 按 Requirement Code 可逐条追溯，列表与实际发送的上下文一一对应。
    full_set = set(full_indices)
    full_requirement_codes = [req_codes[i] for i in full_indices]
    compact_requirement_codes = [
        req_codes[i] for i in range(len(req_codes)) if i not in full_set
    ]

    # Rebuild the note with the final full/compact counts (fixed shape again).
    note_lines[1] = (
        f"- 需求：共 {len(reqs)} 条；完整条目 {full_count} 条（含数据库真实 ID 与描述），"
        f"紧凑条目 {len(reqs) - full_count} 条（仅 RQ 编号与标题，RQ 编号由服务端确定性映射为真实 UUID）。"
    )
    note_text = "\n".join(note_lines)

    parts: list[str] = [goal_line]
    if input_lines:
        assert input_header_structured is not None  # only set when inputs is truthy
        parts.append(input_header_structured)
        parts.extend(input_lines)
    parts.append(req_header)
    parts.extend(chosen)
    if clar_lines:
        parts.append(clar_header)
        parts.extend(clar_lines)
    if risk_lines:
        parts.append(risk_header)
        parts.extend(risk_lines)
    if comp_lines:
        parts.append(comp_header)
        parts.extend(comp_lines)
    parts.append(note_text)
    text = "\n".join(parts)

    sent_tokens = estimate_tokens(text)
    if sent_tokens > capacity:
        raise HTTPException(500, "Solution context exceeds budget after assembly")

    manifest: dict[str, Any] = {
        "strategy": STRATEGY,
        "mode": "structured",
        "budget_tokens": budget,
        "system_estimated_tokens": system_tokens,
        "capacity_tokens": capacity,
        "safety_margin_tokens": SAFETY_MARGIN,
        "sent_estimated_tokens": sent_tokens,
        "batched": False,
        "truncated_by_base_agent": False,
        # R2-SOL-01 Repair F3: 逐需求上下文展示状态。full_requirement_codes 为
        # 以完整条目（含数据库真实 UUID 与描述）进入模型的需求；
        # compact_requirement_codes 为仅以 RQ 编号 + 标题进入的需求。两者互斥
        # 且并集等于全部需求，与本次实际发送的 LLM 上下文一一对应；紧凑条目
        # 不被记录为已完整处理。
        "full_requirement_codes": full_requirement_codes,
        "compact_requirement_codes": compact_requirement_codes,
        "sections": {
            "requirements": {
                "total": len(reqs),
                "full": full_count,
                "compact": len(reqs) - full_count,
                "status": "FULL" if full_count == len(reqs) else "PARTIAL",
            },
            "inputs": {
                "total": len(inputs),
                "included": len(input_lines),
                "clipped": len(clipped_input_titles),
                "per_input_cap_chars": input_cap,
                "status": "FULL" if not clipped_input_titles else "PARTIAL",
            },
            "clarifications": {
                "total": len(clarifications),
                "included": len(clar_lines),
                "omitted": clar_omitted,
                "status": "FULL" if not clar_omitted else "PARTIAL",
            },
            "risks": {
                "total": len(risks),
                "included": len(risk_lines),
                "omitted": risk_omitted,
                "status": "FULL" if not risk_omitted else "PARTIAL",
            },
            "components": {
                "total": len(existing_components),
                "included": len(comp_lines),
                "omitted": comp_omitted,
                "status": "FULL" if not comp_omitted else "PARTIAL",
            },
        },
    }
    return SolutionContext(text=text, manifest=manifest)

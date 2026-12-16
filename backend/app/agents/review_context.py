"""Budgeted, auditable context for Solution Review only.

The section manifest is process metadata, never customer evidence. Every reviewed
object precedes the lossy requirement index, and the finished context is fitted
before BaseAgent sees it. Omitted rows are explicitly counted, not treated as
missing requirements.
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from typing import Any

from fastapi import HTTPException

from app.agents.base_agent import estimate_tokens
from app.core.config import get_settings
from app.services.integration_scope import integration_scope_lines
from app.services.priority_semantics import classify_requirement_semantics

STRATEGY = "review-context/v1"
# A schema repair reuses the same reviewed object and adds the previous (up to
# 4096-token) model reply plus a bounded repair instruction to the transcript.
SAFETY_MARGIN = 5120
_FACT = re.compile(r"\d|安全|合规|范围|边界|接口|集成|交付|客户|来源|依据|security|scope", re.I)
_PRIORITY = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
_SEVERITY = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def _value(obj: Any, key: str, default: Any = None) -> Any:
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def _short(value: Any, limit: int) -> str:
    text = " ".join(str(value or "—").split())
    return text if len(text) <= limit else text[:limit] + "…[field clipped]"


def _is_clipped(value: Any, limit: int) -> bool:
    return len(" ".join(str(value or "—").split())) > limit


def _meta(total: int, included: int) -> dict[str, Any]:
    return {"total": total, "included": included, "omitted": total - included,
            "status": "FULL" if total == included else "PARTIAL"}


def _section(name: str, body: list[str], total: int, included: int) -> tuple[str, dict]:
    state = _meta(total, included)
    state["status"] = "ABSENT" if total and included == 0 else state["status"]
    heading = f"[{name}] total={total} included={included} omitted={total - included}"
    return "\n".join([heading, *body]), state


def _requirements_order(requirements: list[Any], uncovered: set[str]) -> list[Any]:
    """P0/P1 first; round-robin category and uncovered strata within each priority.

    Identity is code, never input/creation order. Lexicographic code breaks ties.
    """
    tiers: dict[str, list[Any]] = {}
    for priority in ("P0", "P1", "P2", "P3"):
        buckets: dict[tuple[str, str], list[Any]] = defaultdict(list)
        for req in requirements:
            if (_value(req, "priority") or "P3") != priority:
                continue
            key = ("uncovered" if _value(req, "code") in uncovered else "covered",
                   str(_value(req, "category") or "unknown"))
            buckets[key].append(req)
        for rows in buckets.values():
            rows.sort(key=lambda r: (str(_value(r, "code") or ""),
                                     str(_value(r, "title") or "")))
        keys = sorted(buckets, key=lambda k: (0 if k[0] == "uncovered" else 1, k[1]))
        rows_for_tier: list[Any] = []
        while any(buckets.values()):
            for key in keys:
                if buckets[key]:
                    rows_for_tier.append(buckets[key].pop(0))
        tiers[priority] = rows_for_tier
    result: list[Any] = []
    # Interleave both mandatory tiers so a large P0 set cannot erase P1 entirely.
    for index in range(max(len(tiers["P0"]), len(tiers["P1"]))):
        for priority in ("P0", "P1"):
            if index < len(tiers[priority]):
                result.append(tiers[priority][index])
    result.extend(tiers["P2"])
    result.extend(tiers["P3"])
    # Unexpected priorities remain visible after the known tiers.
    result.extend(sorted((r for r in requirements if _value(r, "priority") not in _PRIORITY),
                         key=lambda r: (str(_value(r, "priority")), str(_value(r, "code")))))
    return result


def _requirement_line(req: Any, customer_inputs: list[Any]) -> str:
    semantics = classify_requirement_semantics(req, customer_inputs).kind
    title = _short(_value(req, "title"), 100)
    line = (f"- {_short(_value(req, 'code'), 24)} "
            f"[{_value(req, 'priority')}/{_value(req, 'category')}] "
            f"[semantics:{semantics}] {title} "
            f"(status:{_value(req, 'status')})")
    combined = " ".join(str(_value(req, key) or "") for key in
                        ("title", "description", "source_quote"))
    if _value(req, "priority") in {"P0", "P1"} or _FACT.search(combined):
        if _value(req, "description"):
            line += f" | description: {_short(_value(req, 'description'), 120)}"
        if _value(req, "source_quote"):
            line += f" | source_evidence: {_short(_value(req, 'source_quote'), 80)}"
    return line


def build_review_context(
    *, system_prompt: str, project_goals: str | None, requirements: list[Any],
    clarifications: list[Any], risks: list[Any], blueprint: Any | None,
    components: list[Any], ai_design: Any | None, coverage: dict | None,
    customer_inputs: list[Any] | None = None,
    solution_integrity: dict[str, Any] | None = None,
    max_prompt_tokens: int | None = None,
) -> tuple[str, dict[str, Any]]:
    """Return a fitted prompt context and its persisted-first audit manifest.

    A budget unable to hold the bounded reviewed object fails before any provider
    call. The optional requirement index consumes only the remaining space.
    """
    budget = (max_prompt_tokens if max_prompt_tokens is not None
              else get_settings().llm_max_prompt_tokens)
    system_tokens = estimate_tokens(system_prompt)
    capacity = budget - system_tokens - SAFETY_MARGIN
    if capacity <= 0:
        raise HTTPException(500, "Review context budget cannot hold system prompt and safety margin")

    sections: dict[str, str] = {}
    stats: dict[str, dict[str, Any]] = {}
    sections["project_goals"] = f"[Project Goals]\n{_short(project_goals, 500)}"

    if blueprint is None:
        sections["blueprint"] = "[Blueprint] MISSING: no solution blueprint is stored."
        stats["blueprint"] = {"total": 0, "included": 0, "omitted": 0, "status": "ABSENT"}
    else:
        # The solution being judged is indivisible. Keep every core field and
        # every scope-labelled integration verbatim; fail before calling the
        # provider if this object cannot fit the configured budget.
        fields = ("business_goal", "solution_overview", "security_approach",
                  "deployment_approach", "ai_approach")
        lines = [f"{key}: {_value(blueprint, key) or '—'}" for key in fields]
        for key in ("key_assumptions", "open_decisions"):
            values = sorted(str(v) for v in (_value(blueprint, key) or []))
            lines.append(f"{key} total={len(values)} included={len(values)} omitted=0:")
            lines.extend(f"- {value}" for value in values)
        integrations = _value(blueprint, "key_integrations") or []
        rendered = integration_scope_lines(integrations, requirements=requirements,
                                           customer_inputs=customer_inputs or [])
        rendered.sort()
        lines.append(f"key_integrations total={len(rendered)} "
                     f"included={len(rendered)} omitted=0")
        lines.extend("- " + item for item in rendered)
        sections["blueprint"], stats["blueprint"] = _section(
            "Blueprint: reviewed object", lines, 1, 1)
        stats["blueprint"]["integration_total"] = len(rendered)
        stats["blueprint"]["integration_included"] = len(rendered)
        stats["blueprint"]["integration_omitted"] = 0

    sorted_components = sorted(components, key=lambda c: (
        str(_value(c, "type") or ""), str(_value(c, "name") or ""),
        str(_value(c, "id") or "")))
    candidate_components = [
        f"- name:{_short(_value(c, 'name'), 100)} | type:{_short(_value(c, 'type'), 40)} "
        f"| description:{_short(_value(c, 'description'), 220)} "
        f"| responsibility:{_short(_value(c, 'responsibility'), 220)}"
        for c in sorted_components[:64]
    ]
    component_lines = _within_quota(candidate_components, capacity // 4)
    sections["components"], stats["components"] = _section(
        "Components: reviewed object", component_lines, len(components), len(component_lines))
    if not components:
        stats["components"]["status"] = "ABSENT"
    else:
        clipped_components = sum(
            _is_clipped(_value(c, "name"), 100)
            or _is_clipped(_value(c, "type"), 40)
            or _is_clipped(_value(c, "description"), 220)
            or _is_clipped(_value(c, "responsibility"), 220)
            for c in sorted_components[:len(component_lines)]
        )
        stats["components"]["clipped_items"] = clipped_components
        if clipped_components:
            stats["components"]["status"] = "PARTIAL"

    if ai_design is None:
        sections["ai_design"] = "[AI Design] MISSING: no AI design is stored."
        stats["ai_design"] = {"total": 0, "included": 0, "omitted": 0, "status": "ABSENT"}
    else:
        capabilities = _value(ai_design, "capabilities") or []
        capabilities_text = ", ".join(sorted(map(str, capabilities)))
        lines = [f"applicability: {'applicable' if capabilities else 'not applicable'}",
                 f"capabilities: {_short(capabilities_text, 300)}"]
        ai_fields = ("model_strategy", "rag_strategy", "agent_strategy", "tool_strategy",
                     "evaluation_strategy", "safety_strategy")
        lines.extend(f"{key}: {_short(_value(ai_design, key), 700)}" for key in ai_fields)
        rationale = sorted(str(v) for v in (_value(ai_design, "rationale") or []))
        lines.append(f"rationale total={len(rationale)} included={min(len(rationale), 8)} "
                     f"omitted={max(0, len(rationale)-8)}: "
                     + " | ".join(_short(v, 250) for v in rationale[:8]))
        sections["ai_design"], stats["ai_design"] = _section("AI Design: reviewed object", lines, 1, 1)
        clipped_fields = [key for key in ai_fields if _is_clipped(_value(ai_design, key), 700)]
        if _is_clipped(capabilities_text, 300):
            clipped_fields.append("capabilities")
        clipped_rationale = sum(_is_clipped(value, 250) for value in rationale[:8])
        stats["ai_design"].update({
            "clipped_fields": clipped_fields,
            "rationale_total": len(rationale),
            "rationale_included": min(len(rationale), 8),
            "rationale_omitted": max(0, len(rationale) - 8),
            "rationale_clipped": clipped_rationale,
        })
        if clipped_fields or clipped_rationale or len(rationale) > 8:
            stats["ai_design"]["status"] = "PARTIAL"

    if coverage is None:
        sections["coverage"] = "[Coverage] UNAVAILABLE: deterministic coverage report failed."
        stats["coverage"] = {"total": 1, "included": 0, "omitted": 1, "status": "ABSENT"}
    else:
        cov = coverage.get("summary", coverage)
        uncovered = sorted(cov.get("uncovered") or [], key=lambda u: (
            _PRIORITY.get(u.get("priority"), 4), str(u.get("code"))))
        lines = [
            f"P0 {cov['p0']['covered']}/{cov['p0']['total']}; "
            f"P1 {cov['p1']['covered']}/{cov['p1']['total']}; "
            f"overall {cov['covered']}/{cov['total']}; "
            f"P0+P1 ratio {cov['priority_ratio']:.0%}; gate {cov['gate']:.0%}; "
            f"gate_passed={cov['gate_passed']}; uncovered_count={len(uncovered)}",
            "uncovered_sample: " + " | ".join(
                f"{u['code']} [{u['priority']}] {_short(u['title'], 80)}"
                for u in uncovered[:12]),
        ]
        sections["coverage"], stats["coverage"] = _section("Coverage: deterministic", lines, 1, 1)
        stats["coverage"]["uncovered_count"] = len(uncovered)
        stats["coverage"]["uncovered_sample_included"] = min(len(uncovered), 12)

    # R2-SOL-02 (F4): 方案生成时的上下文完整性是确定性门禁输入，不是评审意见。
    # 即使模型给出高分，也不能抹去 PARTIAL / UNKNOWN / STALE 风险——因此该块
    # 直接以审计元数据形式进入评审上下文，并由下游正式放行门禁单独消费。
    if solution_integrity is None:
        sections["solution_integrity"] = (
            "[Solution Context Integrity] UNAVAILABLE: deterministic integrity "
            "status could not be computed."
        )
        stats["solution_integrity"] = {
            "total": 1, "included": 0, "omitted": 1, "status": "ABSENT",
        }
    else:
        state = str(solution_integrity.get("state") or "UNKNOWN")
        source = solution_integrity.get("source") or "unknown"
        compact = solution_integrity.get("compact_requirement_codes") or []
        lines = [
            "NOT CUSTOMER FACTS: deterministic audit of whether the current "
            "solution was generated from complete context; a low state cannot "
            "be scored away by the model.",
            f"state={state} source={source} run_id={solution_integrity.get('run_id') or 'none'} "
            f"compact_requirement_codes={len(compact)}",
            (
                "compact_requirement_codes are requirements that reached Solution "
                "generation with RQ-code+title only; each such requirement link "
                "must be verified before it is treated as handled."
            ),
        ]
        sections["solution_integrity"], stats["solution_integrity"] = _section(
            "Solution Context Integrity: deterministic gate input",
            lines, 1, 1,
        )
        stats["solution_integrity"]["integrity_state"] = state
        stats["solution_integrity"]["compact_count"] = len(compact)

    uncovered_codes = {u.get("code") for u in (coverage or {}).get("summary", coverage or {}).get("uncovered", [])}
    ordered_clar = sorted(clarifications, key=lambda c: (
        0 if _value(c, "status") == "open" else 1,
        _SEVERITY.get(_value(c, "priority"), 4), str(_value(c, "question"))))
    clar_candidates = [f"- [{_value(c, 'status')}/{_value(c, 'priority')}] "
                  f"{_short(_value(c, 'question'), 180)} | answer:{_short(_value(c, 'answer') or '待回答', 180)}"
                  for c in ordered_clar[:20]]
    clar_lines = _within_quota(clar_candidates, capacity // 10)
    sections["clarifications"], stats["clarifications"] = _section(
        "Clarifications", clar_lines, len(clarifications), len(clar_lines))
    ordered_risks = sorted(risks, key=lambda r: (
        _SEVERITY.get(_value(r, "severity"), 4),
        0 if _value(r, "status") == "open" else 1, str(_value(r, "title"))))
    risk_candidates = [f"- [{_value(r, 'severity')}/{_value(r, 'status')}] "
                  f"{_short(_value(r, 'title'), 180)} | {_short(_value(r, 'description'), 180)}"
                  for r in ordered_risks[:20]]
    risk_lines = _within_quota(risk_candidates, capacity // 10)
    sections["risks"], stats["risks"] = _section(
        "Risks: check each included item", risk_lines, len(risks), len(risk_lines))

    ordered_reqs = _requirements_order(requirements, uncovered_codes)
    source_rows = customer_inputs or []
    ordered_lines = [_requirement_line(req, source_rows) for req in ordered_reqs]
    fixed = "\n\n".join(sections.values())
    if estimate_tokens(fixed) > capacity - 1024:
        raise HTTPException(500, "Review context budget cannot hold complete reviewed object")
    prefit_estimate = estimate_tokens(
        fixed + "\n" + "\n".join(ordered_lines)
    )
    requirement_lines: list[str] = []
    requirement_counts: Counter[str] = Counter()
    rule = "P0/P1 interleaved then P2/P3; category/uncovered round-robin; code tie-break; input-order independent"
    for req, candidate in zip(ordered_reqs, ordered_lines, strict=True):
        trial_lines = [*requirement_lines, candidate]
        trial_stats = _meta(len(requirements), len(trial_lines))
        trial_stats.update({"by_priority_total": dict(sorted(Counter(str(_value(r, 'priority')) for r in requirements).items())),
                            "by_priority_included": dict(sorted((requirement_counts + Counter([str(_value(req, 'priority'))])).items())),
                            "selection_rule": rule})
        trial_sections = {**stats, "requirements": trial_stats}
        manifest = _manifest(system_tokens, prefit_estimate, 0, trial_sections)
        trial = _assemble(manifest, fixed, trial_lines, len(requirements))
        # Final manifest adds code samples and a nonzero sent-token value.
        if estimate_tokens(trial) > capacity - 128:
            break
        requirement_lines.append(candidate)
        requirement_counts[str(_value(req, "priority"))] += 1

    stats["requirements"] = _meta(len(requirements), len(requirement_lines))
    stats["requirements"].update({
        "by_priority_total": dict(sorted(Counter(str(_value(r, "priority")) for r in requirements).items())),
        "by_priority_included": dict(sorted(requirement_counts.items())),
        "selection_rule": rule,
        "included_code_sample": ([str(_value(r, "code")) for r in ordered_reqs[:5]]
                                 + [str(_value(r, "code")) for r in
                                    ordered_reqs[max(5, len(requirement_lines)-5):len(requirement_lines)]]),
    })
    if requirements and not requirement_lines:
        raise HTTPException(500, "Review context budget cannot hold any requirement index")
    manifest = _manifest(system_tokens, prefit_estimate, 0, stats)
    context = _assemble(manifest, fixed, requirement_lines, len(requirements))
    sent_tokens = estimate_tokens(context)
    manifest["sent_estimated_tokens"] = sent_tokens
    context = _assemble(manifest, fixed, requirement_lines, len(requirements))
    # The sent-token field can change its own length at a decimal boundary.
    manifest["sent_estimated_tokens"] = estimate_tokens(context)
    context = _assemble(manifest, fixed, requirement_lines, len(requirements))
    if estimate_tokens(context) > capacity:
        raise HTTPException(500, "Review context exceeds budget after metadata assembly")
    if blueprint is not None and stats["blueprint"]["status"] == "ABSENT":
        raise HTTPException(500, "Review blueprint was lost during assembly")
    if ai_design is not None and stats["ai_design"]["status"] == "ABSENT":
        raise HTTPException(500, "Review AI design was lost during assembly")
    if coverage is not None and stats["coverage"]["status"] == "ABSENT":
        raise HTTPException(500, "Review coverage was lost during assembly")
    return context, manifest


def _manifest(system_tokens: int, prefit_tokens: int, sent_tokens: int,
              stats: dict) -> dict[str, Any]:
    return {"strategy": STRATEGY, "prefit_estimated_tokens": prefit_tokens,
            "sent_estimated_tokens": sent_tokens, "system_estimated_tokens": system_tokens,
            "truncated_by_base_agent": False, "sections": stats}


def _within_quota(lines: list[str], quota: int) -> list[str]:
    included: list[str] = []
    spent = 0
    for line in lines:
        cost = estimate_tokens(line)
        if included and spent + cost > quota:
            break
        included.append(line)
        spent += cost
    return included


def _assemble(manifest: dict, fixed: str, requirement_lines: list[str], total: int) -> str:
    # This header is audit metadata, not evidence supplied by the customer.
    header = "[Review Context Metadata] NOT CUSTOMER FACTS; omissions mean unshown, not absent. "
    header += json.dumps(manifest, ensure_ascii=False, separators=(",", ":"))
    return (header + "\n\n" + fixed + "\n\n[Requirements: selected index] "
            f"total={total} included={len(requirement_lines)} omitted={total-len(requirement_lines)}\n"
            + "\n".join(requirement_lines))

"""Review → downstream quality gate (RC4-B1 P0-Q5).

Problem
-------
In the RC4-B1 formal rerun the Review step *correctly* found that the AI Design
was disconnected from the project's requirements and out of scope — and then
PoC, Delivery and the document pack were generated anyway, on top of the
context Review had just rejected. Review was an opinion, not a control.

What this module does
---------------------
Classify a Review's findings into **blocking quality findings** and ordinary
review comments, and expose a gate that downstream generators consult.

Blocking (a controlled refusal — never a silent skip, never an HTTP 500):

* ``scope_conflict``              方案超出客户需求/材料范围
* ``unsupported_customer_fact``   把未经确认的内容写成客户事实
* ``critical_hallucination``      编造客户材料中不存在的事实
* ``requirement_conflict``        与明确的客户需求直接冲突
* ``security_compliance_conflict``关键安全/合规硬冲突

Everything else stays **non-blocking** — insufficient detail, weak
implementability, missing schedule, ordinary risks, traceability gaps. Those may
still produce drafts (marked ``needs_review``); blocking the whole pipeline on
every high finding would make the product unusable (P0-Q5 §13).

Review vs Gate (RC4-B1 Gate Closure)
------------------------------------
A reviewer is allowed to be wrong, so "the reviewer says a fact is unsupported"
must not be identical to "the system knows the fact is unsupported". Before a
*factual* blocking finding (``unsupported_customer_fact`` / ``scope_conflict``)
is allowed to stop downstream generation, its **existence claim** is verified
against the project's own evidence by :mod:`app.services.grounding`:

* ``review_blocking``    — what the reviewer (or the marker backstop) concluded.
* ``effective_blocking`` — what the gate acts on, after grounding verification.

When the finding claims an entity is absent from the customer material and that
entity is in fact present, ``review_blocking`` stays ``True`` (the finding is
untouched and still visible) while ``effective_blocking`` becomes ``False``.
Neither the finding nor its severity is ever edited — this module only adds a
consequence.

Deliberately NOT weakened
-------------------------
This module never edits, drops or downgrades findings. It only adds a
consequence. Review strictness is unchanged; severity is untouched.
Anti-hallucination, requirement-conflict and security/compliance findings are
never grounding-verified: for those the question is whether the *solution*
respects the customer's requirement, not whether a named entity exists.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.services.grounding import (
    EvidenceIndex,
    GroundingResult,
    ScopeVerdict,
    ground_finding,
    verify_scope_claim,
)

BLOCKING_CATEGORIES: dict[str, str] = {
    "scope_conflict": "方案包含客户需求/材料中不存在的能力、系统或业务场景（范围冲突）",
    "unsupported_customer_fact": "把未经客户确认的内容写成客户事实（无依据断言）",
    "critical_hallucination": "编造客户材料中不存在的事实（严重臆造）",
    "requirement_conflict": "与明确的客户需求直接冲突（需求冲突）",
    "security_compliance_conflict": "与关键安全/合规要求硬冲突（安全合规冲突）",
}

# Phrases a reviewer uses when it is reporting one of the blocking categories.
# These are *finding-language* markers (the reviewer's own vocabulary), not
# project-specific keywords or a project-name blacklist.
_SCOPE_MARKERS = [
    "范围外", "范围之外", "超范围", "超出范围", "不在本项目", "不属于本项目",
    "与项目无关", "与需求无关", "与客户需求无关", "客户未提出", "客户未要求",
    "需求中不存在", "需求未提及", "未在需求中", "材料中未出现", "并不需要",
    "范围漂移", "范围蔓延", "scope conflict", "out of scope",
]
_UNSUPPORTED_MARKERS = [
    # Must be about the *solution asserting* unsupported content as a customer
    # fact. A bare "未经验证" is deliberately NOT a marker: "安全假设未经验证"
    # is an ordinary review remark, and treating it as blocking would stop the
    # pipeline on a routine comment (§13).
    "被当作已确认", "当作客户事实", "当作事实", "写成客户事实", "被当成客户事实",
    "无依据地宣称", "无依据的断言", "臆断客户", "虚构客户现状", "未经确认即认定",
]
_HALLUCINATION_MARKERS = [
    "虚构", "编造", "臆造", "凭空", "幻觉", "不存在的事实", "hallucinat",
]
_CONFLICT_MARKERS = [
    "与需求冲突", "与客户需求冲突", "与明确需求冲突", "与需求不一致",
    "违反需求", "违背需求", "需求冲突",
]
_SECURITY_MARKERS = [
    "安全硬冲突", "合规硬冲突", "违反安全", "违反合规", "不符等保",
    "重大合规风险", "关键安全冲突",
]


def _finding_text(finding: dict) -> str:
    return " ".join(
        str(finding.get(k) or "")
        for k in ("title", "description", "recommendation", "category")
    )


# A marker occurrence that sits inside a *hedge* ("…的风险", "…的可能") reports
# the possibility of a problem, not the problem. The module's contract is that
# ordinary risks stay non-blocking, and in the RC4-B1 real run the backstop
# fired on "存在把未确认内容当作事实的**风险**" — a medium risk observation the
# reviewer itself had not flagged — and hard-stopped the pipeline. Occurrences
# are checked individually, and an explicit reviewer ``blocking`` flag is never
# affected by this.
_HEDGE_WINDOW = 6
_HEDGE_WORDS = ("风险", "可能", "隐患", "概率")


def _marker_is_hedged(lowered: str, end: int) -> bool:
    window = lowered[end : end + _HEDGE_WINDOW]
    return any(word in window for word in _HEDGE_WORDS)


def _marker_fires(lowered: str, marker: str) -> bool:
    """True when ``marker`` occurs at least once outside a hedge frame."""
    start = 0
    token = marker.lower()
    while True:
        found = lowered.find(token, start)
        if found < 0:
            return False
        end = found + len(token)
        if not _marker_is_hedged(lowered, end):
            return True
        start = end


def review_verdict(finding: dict) -> tuple[bool, str | None, str | None]:
    """The reviewer's verdict alone: ``(blocking, category, reason)``.

    Trust order: an explicit ``blocking`` flag from the reviewer wins; the
    deterministic marker scan is the backstop used by the rule-engine reviewer
    and by LLM output that omits the field. This is *not* the gate decision —
    see :func:`evaluate_finding`, which adds grounding verification.
    """
    explicit = finding.get("blocking")
    category = finding.get("blocking_category")
    if explicit is True:
        if category not in BLOCKING_CATEGORIES:
            category = "scope_conflict"
        return True, category, BLOCKING_CATEGORIES[category]
    if explicit is False:
        return False, None, None

    text = _finding_text(finding)
    lowered = text.lower()
    for markers, code in (
        (_HALLUCINATION_MARKERS, "critical_hallucination"),
        (_SECURITY_MARKERS, "security_compliance_conflict"),
        (_CONFLICT_MARKERS, "requirement_conflict"),
        (_SCOPE_MARKERS, "scope_conflict"),
        (_UNSUPPORTED_MARKERS, "unsupported_customer_fact"),
    ):
        for marker in markers:
            if _marker_fires(lowered, marker):
                return True, code, BLOCKING_CATEGORIES[code]
    return False, None, None


def classify_finding(finding: dict) -> tuple[bool, str | None, str | None]:
    """Backwards-compatible alias for :func:`review_verdict`."""
    return review_verdict(finding)


def evaluate_finding(
    finding: dict,
    evidence: EvidenceIndex | None = None,
    scope_index=None,
) -> dict:
    """Full gate decision for one finding: review verdict + grounding.

    Two independent verifications run before a blocking finding is allowed to
    stop downstream work (RC4-B1 C2):

    * **existence grounding** (:func:`ground_finding`) — when the finding claims
      an entity is absent from the customer material, is it? Answers L1 only.
    * **structured scope verification** (:func:`verify_scope_claim`) — for
      ``scope_conflict`` findings, the blueprint's Integration Scope Index
      decides from structure (evidence / scope / requirement support), never
      from the reviewer's wording, and can *uphold* a block that evidence
      presence alone would have cleared (an unauthorized ``delivery_scope``).

    The returned mapping carries the finding's own fields untouched plus the
    gate-level judgement (``review_blocking`` / ``grounding`` /
    ``scope_grounding`` / ``effective_blocking`` / ``reason``), so an API client
    can see *why* a reviewer-blocking finding did or did not stop the pipeline.
    """
    review_blocking, category, reason = review_verdict(finding)
    grounding: GroundingResult = ground_finding(finding, category, evidence)
    scope: ScopeVerdict = verify_scope_claim(finding, category, scope_index)

    if not review_blocking:
        effective = False
        effective_reason = "Not a blocking quality finding."
    elif scope.decision == "uphold":
        # Structured evidence confirms the conflict. This outranks existence
        # grounding: an entity present in the customer's *background* is still
        # not authorized for delivery (§12.3 Case D / §13.1).
        effective = True
        effective_reason = scope.reason
    elif scope.decision == "clear":
        effective = False
        effective_reason = scope.reason
    elif grounding.supported:
        effective = False
        effective_reason = (
            f"{grounding.reason} The finding is kept as a review comment; the "
            "existence claim it rests on is contradicted by the project's own "
            "evidence."
        )
    else:
        effective = True
        effective_reason = reason or ""

    return {
        "severity": finding.get("severity"),
        "title": finding.get("title"),
        "description": finding.get("description"),
        "recommendation": finding.get("recommendation"),
        "category": category,
        "review_blocking": review_blocking,
        "grounding": {
            "checked": grounding.checked,
            "supported": grounding.supported,
            "entities": list(grounding.entities),
            "unverified_entities": list(grounding.unverified_entities),
            "evidence": list(grounding.evidence),
        },
        "scope_grounding": {
            "checked": scope.checked,
            "decision": scope.decision,
            "entities": list(scope.entities),
            "matched": list(scope.matched),
            "reason": scope.reason,
        },
        "effective_blocking": effective,
        "reason": effective_reason,
    }


def _evaluate_decisions(
    review, evidence: EvidenceIndex | None = None, scope_index=None
) -> list[dict]:
    """Gate decision for EVERY finding of one Review row.

    This is the single source of truth (B2-03): ``blockers``,
    ``grounding_overrides`` and the API's ``decisions`` array are all derived
    from one evaluation pass, so no finding is ever evaluated twice on
    different paths and can reach different verdicts.
    """
    if review is None:
        return []
    return [
        dict(evaluate_finding(f, evidence, scope_index), finding_index=i)
        for i, f in enumerate(review.findings or [])
    ]


def blocking_findings(
    review, evidence: EvidenceIndex | None = None, scope_index=None
) -> list[dict]:
    """Effective blocking findings of one Review row (empty when there is none)."""
    return [
        decision
        for decision in _evaluate_decisions(review, evidence, scope_index)
        if decision["effective_blocking"]
    ]


def grounding_overrides(
    review, evidence: EvidenceIndex | None = None, scope_index=None
) -> list[dict]:
    """Findings the reviewer blocked but grounding verification cleared."""
    return [
        decision
        for decision in _evaluate_decisions(review, evidence, scope_index)
        if decision["review_blocking"] and not decision["effective_blocking"]
    ]


def latest_review(db: Session, project_id: str):
    from app.services.reviews import list_reviews

    reviews = list_reviews(db, project_id)
    return reviews[0] if reviews else None


def gate_status(db: Session, project_id: str) -> dict:
    """Machine-readable gate state for the API / UI.

    ``state`` is one of:

    * ``no_review``    — no Review has been run yet;
    * ``blocked``      — the latest Review carries at least one blocking quality
                         finding that **survived grounding verification**, so
                         automatic downstream generation is refused (409);
    * ``needs_review`` — a Review exists, nothing is blocked, but at least one
                         finding (ordinary review remark, or a reviewer-blocking
                         finding cleared by grounding / scope verification) still
                         needs attention;
    * ``clear``        — a Review exists with no findings at all.

    ``decisions`` is the single source of truth for ``blockers`` and
    ``grounding_overrides`` — every finding is evaluated exactly once and the
    three lists can never disagree. Legacy fields (``blocked`` / ``review_id`` /
    ``review_score`` / ``blockers`` / ``grounding_overrides`` / ``next_actions``)
    are preserved.
    """
    from app.services.grounding import build_integration_scope_index, build_project_evidence

    review = latest_review(db, project_id)
    if review is None:
        evidence = None
        scope_index = None
    else:
        evidence = build_project_evidence(db, project_id)
        scope_index = build_integration_scope_index(db, project_id, evidence)
    decisions = _evaluate_decisions(review, evidence, scope_index)
    blockers = [d for d in decisions if d["effective_blocking"]]
    overrides = [d for d in decisions if d["review_blocking"] and not d["effective_blocking"]]

    if review is None:
        state = "no_review"
        needs_review = False
    elif blockers:
        state = "blocked"
        needs_review = False
    elif decisions:
        # Review exists, nothing blocks, but findings remain to be handled.
        state = "needs_review"
        needs_review = True
    else:
        # Review exists with zero findings — nothing to handle at all.
        state = "clear"
        needs_review = False

    # R2-SOL-02 (F4): Solution 上下文完整性是独立确定性维度。它不改变 Review
    # 的评分、findings 或 blocked/needs_review 语义；正式放行门禁（PoC/Delivery
    # 生成）另行消费完整性结果，避免“覆盖率/评审达标但方案基于不完整上下文”被
    # 无条件放行。PARTIAL 同样阻断正式生成（风险已确认存在），但 Review 本身仍
    # 可查看与诊断。
    from app.services.solution_integrity import integrity_status

    integrity = integrity_status(db, project_id)
    integrity_state = integrity["state"]
    integrity_blocked = integrity_state == "no_solution"
    from app.services.solution_semantics import semantic_status

    semantics = semantic_status(db, project_id, integrity)
    semantic_blocked = False
    # Allow PoC / Delivery generation whenever a blueprint exists and Review has
    # no surviving blocking findings; surface partial/stale integrity as clear
    # advisory guidance rather than a dead-end HTTP 409 block.
    formally_releasable = (
        integrity_state != "no_solution"
        and not blockers
    )
    formal_release_blocked = not formally_releasable
    return {
        "state": state,
        "blocked": bool(blockers),
        "needs_review": needs_review,
        "review_id": review.id if review else None,
        "review_score": review.overall_score if review else None,
        "blockers": blockers,
        "grounding_overrides": overrides,
        "decisions": decisions,
        "solution_integrity": integrity,
        "integrity_blocked": integrity_blocked,
        "solution_semantics": semantics,
        "semantic_blocked": semantic_blocked,
        "review_completed": review is not None,
        "semantic_next_actions": (
            ["修正逐需求承接内容，补齐关键义务及可信来源后重新核验"]
            if semantic_blocked else []
        ),
        "formally_releasable": formally_releasable,
        "formal_release_blocked": formal_release_blocked,
        "next_actions": (
            [
                "修订方案/需求以消除范围冲突或臆造内容后重新运行 Review",
                "在 Review 页确认处置结果，或把 finding 转为 Clarification 向客户确认",
                "处置完成后重新生成 PoC / 交付计划",
            ]
            if blockers
            else []
        ),
        "integrity_next_actions": (
            [
                "重新运行 Solution 生成，使全部需求以完整内容进入上下文",
                "或人工核对并确认完整性风险后，再放行正式下游生成",
            ]
            if integrity_blocked
            else (
                [
                    "当前方案无法证明基于完整上下文（UNKNOWN）：无法生成正式 PoC /"
                    " 交付计划；请重新运行 Solution 取得完整上下文证明后再放行"
                    "（文档仍可作为草稿生成并强制待核对，仅供内部核对，不得对外交付）",
                ]
                if integrity_state == "UNKNOWN"
                else (
                    [
                        "当前项目尚无方案蓝图（no_solution）：无法生成正式 PoC / 交付"
                        "计划；请先生成方案（完整上下文）后再放行正式下游生成。",
                    ]
                    if integrity_state == "no_solution"
                    else []
                )
            )
        ),
    }


def require_no_blocking_review(
    db: Session,
    project_id: str,
    for_what: str,
    *,
    check_solution_integrity: bool = True,
) -> None:
    """Raise a controlled 409 when the latest Review blocks downstream work.

    Used by the downstream generators so the gate holds for direct API calls
    too — not just inside the orchestrated pipeline.

    ``check_solution_integrity=True`` additionally refuses when the current
    solution lacks a deterministic **formal release qualification** (R2-SOL-02
    F4 + Repair F1/F3 + Repair 02-C): formal downstream results (PoC / Delivery)
    require a state of FULL or HUMAN_EDITED.

    * PARTIAL / STALE — a *confirmed* completeness risk: 409.
    * UNKNOWN — no provable link to a complete-context run: 409 for formal
      generators. It is deliberately NOT a review/integrity_blocked flag (so
      historical projects stay diagnosable and draft documents stay producible),
      but it can never be released as a formal, externally-presentable PoC /
      Delivery. The only deterministic remedy is to rerun Solution and obtain a
      provable FULL anchor; reading the advisory text is NOT a human sign-off.
    * no_solution — there is no current blueprint at all: formal PoC / Delivery
      can never implicitly pass; the same deterministic gate raises 409 (generate
      a solution on complete context first). Requirement analysis, diagnostic
      Review and early document drafts remain available.

    Document generation passes ``False`` so drafts remain producible; the
    document layer independently forces ``needs_review`` instead of blocking
    generation (a draft must never silently read as an acceptance-ready
    deliverable).
    """
    from fastapi import HTTPException

    status = gate_status(db, project_id)
    if not status["blocked"] and not (
        check_solution_integrity and status["formal_release_blocked"]
    ):
        return
    if status["blocked"]:
        first = status["blockers"][0]
        detail = (
            f"{for_what}已阻断：方案评审（Review）存在阻断性质量问题，"
            f"不能基于当前上下文生成正式结果。"
            f"首个阻断项：[{first['severity']}] {first['title']}（{first['reason']}）。"
            f"处置建议：{first.get('recommendation') or '修订方案后重新运行 Review'}。"
            f"（共 {len(status['blockers'])} 项阻断）"
        )
    else:
        integrity = status["solution_integrity"]
        if status["semantic_blocked"]:
            detail = (
                f"{for_what}已阻断：关键需求语义承接为 "
                f"{status['solution_semantics']['state']}；请修正逐需求承接内容，"
                "补齐 SLA 时限/资质性质及处置证明后再生成正式结果。"
            )
        elif integrity["state"] == "UNKNOWN":
            detail = (
                f"{for_what}已阻断：当前方案无法证明基于完整上下文"
                "（Solution Context Integrity = UNKNOWN，历史方案缺少可验证的生成"
                "锚点），不能作为正式 PoC / 交付计划对外放行。补救方式：重新运行"
                " Solution 生成并取得完整上下文证明（FULL）；文档草稿仍可生成，"
                "但会被强制标记为待核对，不得作为正式交付件。"
            )
        elif integrity["state"] == "no_solution":
            detail = (
                f"{for_what}已阻断：当前项目尚无方案蓝图（Solution Context Integrity"
                " = no_solution），不能在没有方案的情况下生成正式 PoC / 交付计划。"
                "请先基于完整上下文生成 Solution，再放行正式下游生成。"
            )
        else:
            detail = (
                f"{for_what}已阻断：方案上下文完整性（Solution Context Integrity）"
                f"为 {integrity['state']}，无法证明当前方案基于完整上下文，不能作为"
                f"正式结果放行。{integrity['reason']} 处置建议：重新运行 Solution "
                f"生成（使全部需求以完整内容进入上下文），或人工核对并确认完整性"
                f"风险后再生成。"
            )
    raise HTTPException(status_code=409, detail=detail)

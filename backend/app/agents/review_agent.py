"""Solution Reviewer Agent (spec table 8 / §17).

LLM-first with deterministic rule-engine fallback. The rule engine
(review_engine.review_solution + reviews.create_review) produces findings and
an overall score; the AgentRun records the execution path explicitly.
"""
from __future__ import annotations

import logging

from pydantic import BaseModel, Field

from app.agents.base_agent import BaseAgent
from app.agents.review_context import build_review_context
from app.services.review_engine import review_solution
from app.services.reviews import create_review
from app.services.review_semantics import (
    ReviewSemanticError, validate_findings_isolated,
    validate_or_reconcile_review_findings,
)
from app.models.review_raw_output import persist_raw_output


class ReviewFindingItem(BaseModel):
    severity: str = Field(pattern="^(critical|high|medium|low)$")
    category: str
    title: str
    description: str | None = None
    recommendation: str | None = None
    related_requirement_codes: list[str] = Field(default_factory=list)
    # RC4-B1 P0-Q5: the reviewer classifies its own findings for consequence.
    # Default False: a finding is only blocking when the reviewer names an
    # evidence-backed scope conflict / unsupported fact / hallucination /
    # requirement conflict / hard security-compliance conflict. Reporting is
    # unchanged — this field never removes or downgrades a finding (§15).
    blocking: bool = False
    blocking_category: str | None = Field(
        default=None,
        description=(
            "scope_conflict | unsupported_customer_fact | critical_hallucination | "
            "requirement_conflict | security_compliance_conflict"
        ),
    )


class ReviewScores(BaseModel):
    """The three axes the reviewer scores independently (RC4-B1 P1-2 / B1-Q04).

    `reviews.scores` (JSONB) has existed in the model since it was written and
    the deterministic reviewer has always filled it, but the LLM path declared
    only `overall_score` + `findings` and then persisted `scores = {}` on
    purpose — so every LLM review lost the breakdown its own prompt had already
    asked for (the B1 run's raw reply carried
    `{"requirement_coverage": 30, "security": 35, "delivery_feasibility": 25}`
    and the persisted row was `{}`).

    Deliberately **required**: a review missing the axes is an incomplete
    result, and the §17.1 contract is then "repair it, or fail" — never
    "succeed with an empty object". Nothing here is derived from
    `overall_score`: splitting one number into three identical values would be
    fabrication.
    """

    requirement_coverage: int = Field(ge=0, le=100)
    security: int = Field(ge=0, le=100)
    delivery_feasibility: int = Field(ge=0, le=100)


class ReviewResultSchema(BaseModel):
    overall_score: float = Field(ge=0, le=100)
    scores: ReviewScores
    findings: list[ReviewFindingItem]


class ReviewAgent(BaseAgent):
    name = "review"
    prompt_version = "review/v1"
    output_schema = ReviewResultSchema

    def _fit_prompt(self, system_prompt: str, input_context: str) -> tuple[str, str]:
        fitted, note = super()._fit_prompt(system_prompt, input_context)
        if note:
            logging.getLogger(__name__).warning(
                "review context trimmed to fit prompt budget (%s); continuing with fitted context",
                note,
            )
        return fitted, note


class ReviewRunResult:
    def __init__(self, review, run_id: str | None, status: str):
        self.review = review
        self.run_id = run_id
        self.status = status


def run_review_agent(db, project_id: str) -> ReviewRunResult:
    from app.models.project import Project
    from app.services.clarifications import list_clarifications
    from app.services.inputs import list_inputs
    from app.services.requirements import list_requirements
    from app.services.risks import list_risks
    from app.services.ai_design_service import get_ai_design as _get_ai_design
    from app.services.solution import get_blueprint, list_components

    agent = ReviewAgent()
    task = "审查方案完整性并输出评审发现（Solution Review）"
    if not agent.llm.configured:
        # BaseAgent.run_llm records the fallback AgentRun before consulting the
        # system prompt or provider budget. No provider prompt exists on this
        # path, so Review's lossless Blueprint fit must not gate rule-based QA.
        fallback_context = (
            "[Review Context Metadata]\n"
            "provider_configured=false\n"
            "review_mode=deterministic_fallback\n"
            "provider_prompt_not_assembled=true"
        )
        status, _, run = agent.run_llm(db, project_id, task, fallback_context,
                                       max_tokens=8192)
        review = create_review(db, project_id)
        return ReviewRunResult(review, run.id, status)

    project = db.get(Project, project_id)
    # review 不设需求闸门：它是质检器而非生成器——对空方案如实打低分、
    # 报「缺少已提取需求」finding 正是职责（test_review_flags_missing_requirements）。
    requirements = list_requirements(db, project_id)
    clarifications = list_clarifications(db, project_id)
    risks = list_risks(db, project_id)
    blueprint = get_blueprint(db, project_id)
    ai_design = _get_ai_design(db, project_id)
    components = list_components(db, project_id) if blueprint else []

    from app.services.coverage import coverage_report
    from app.services.solution_integrity import integrity_status

    coverage = coverage_report(db, project_id)
    # R2-SOL-02 (F4): 把方案生成时的上下文完整性作为确定性门禁输入注入评审，
    # 使 Review 能识别 PARTIAL / UNKNOWN / STALE，而不是让 LLM 自行抹去风险。
    solution_integrity = integrity_status(db, project_id)
    customer_inputs = list_inputs(db, project_id)
    input_context, _manifest = build_review_context(
        system_prompt=agent._prompt(),
        project_goals=project.goals if project else None,
        requirements=requirements,
        clarifications=clarifications,
        risks=risks,
        blueprint=blueprint,
        components=components,
        ai_design=ai_design,
        coverage=coverage,
        customer_inputs=customer_inputs,
        solution_integrity=solution_integrity,
    )

    status, data, run = agent.run_llm(db, project_id, task, input_context, max_tokens=8192)
    if status == "fallback":
        review = create_review(db, project_id)
        _stamp_provenance(db, review, review_type="deterministic_fallback",
                          score_basis="fallback", recovery={
                              "raw_output_id": None,
                              "recovered": [], "rejected": [],
                              "blocking_rejected": [],
                              "blocking_fail_closed": False,
                              "counts": {"llm": 0, "recovered": 0, "rejected": 0},
                          })
        return ReviewRunResult(review, run.id, "fallback")
    if status == "success":
        # IC-04: preserve the provider's complete answer BEFORE anything can
        # reject or rewrite it. Run 04 lost exactly this: the rejection reason
        # was written over `run.output`, so the only copy of the LLM's JSON —
        # the thing that would have shown whether finding[4] was missing a
        # reference or merely formatted one — was gone for good.
        raw_row = persist_raw_output(
            db, project_id=project_id, agent_run_id=run.id, stage="llm_raw",
            raw_text=_raw_review_text(data),
        )
        try:
            if _recovery_enabled():
                kept, rejected = validate_findings_isolated(
                    data["findings"], requirements, customer_inputs,
                )
                blocking_rejected = [r for r in rejected if r["blocking"]]
                # D-05 fail-closed: an untrusted BLOCKING verdict is not "no
                # verdict". Dropping it silently would hide an unverified claim
                # that something cannot go live, so the whole review stays on
                # the deterministic fallback.
                if blocking_rejected or not kept:
                    _record_rejection(
                        db, run,
                        "Review semantic validation rejected "
                        f"{len(rejected)} finding(s)"
                        + (" (including blocking)" if blocking_rejected else ""),
                    )
                    review = create_review(db, project_id)
                    _stamp_provenance(
                        db, review, review_type="deterministic_fallback",
                        score_basis="fallback",
                        recovery={
                            "raw_output_id": raw_row.id,
                            "recovered": [], "rejected": rejected,
                            "blocking_rejected": [r["index"] for r in blocking_rejected],
                            "blocking_fail_closed": bool(blocking_rejected),
                            "counts": {
                                "llm": 0, "recovered": 0, "rejected": len(rejected),
                            },
                        },
                    )
                    return ReviewRunResult(review, run.id, "fallback")
                safe_findings = kept
                partial = bool(rejected)
            else:
                safe_findings = validate_or_reconcile_review_findings(
                    data["findings"], requirements, customer_inputs,
                )
                rejected, blocking_rejected, partial = [], [], False
        except ReviewSemanticError as exc:
            # Legacy behaviour (recovery disabled): the provider answered, but
            # its semantic attribution is unsafe. Keep an audit reason and
            # return a complete deterministic Review.
            _record_rejection(
                db, run, f"Review semantic validation rejected LLM findings: {exc}"
            )
            review = create_review(db, project_id)
            _stamp_provenance(db, review, review_type="deterministic_fallback",
                              score_basis="fallback", recovery={
                                  "raw_output_id": raw_row.id,
                                  "recovered": [], "rejected": [],
                                  "blocking_rejected": [],
                                  "blocking_fail_closed": True,
                                  "counts": {"llm": 0, "recovered": 0, "rejected": 0},
                              })
            return ReviewRunResult(review, run.id, "fallback")
        # persist LLM findings into a Review with the LLM-computed score
        review = create_review(db, project_id)
        review.overall_score = int(round(float(data["overall_score"])))
        # RC4-B1 P1-2: persist the reviewer's own per-axis scores. The schema
        # makes them mandatory, so this cannot silently fall back to `{}` — a
        # review whose axes are missing fails validation and is repaired (or
        # fails loudly) inside `run_llm`.
        scores = data["scores"]
        review.scores = {
            "requirement_coverage": int(scores["requirement_coverage"]),
            "security": int(scores["security"]),
            "delivery_feasibility": int(scores["delivery_feasibility"]),
        }
        review.findings = [
            {
                "severity": f["severity"],
                "category": f["category"],
                "title": f["title"],
                "description": f.get("description"),
                "recommendation": f.get("recommendation"),
                "status": "open",
                # P0-Q5: carry the reviewer's blocking classification through to
                # persistence so the downstream gate (review_gate) can act on it.
                "blocking": bool(f.get("blocking")),
                "blocking_category": f.get("blocking_category"),
                "related_requirement_codes": f.get("related_requirement_codes", []),
                # B2-R4-F-05: audit trail when RQ codes were recovered from
                # prose into the structured field (deterministic, source-backed).
                # The provider's own title/description/recommendation are never
                # overwritten; this extra key only records the repair.
                "rq_recovery": f.get("rq_recovery"),
            }
            for f in safe_findings
        ]
        # D-05: record what actually produced this review. With findings
        # removed, the LLM's own scores were computed over a larger set, so
        # they still stand but do not cover the dropped ones — that is
        # `original_with_caveat`, never a silent pass.
        _stamp_provenance(
            db, review,
            review_type=("llm_partial" if partial else "llm"),
            score_basis=("original_with_caveat" if partial else None),
            recovery={
                "raw_output_id": raw_row.id,
                "recovered": [f.get("related_requirement_codes", []) for f in safe_findings],
                "rejected": rejected,
                "blocking_rejected": [],
                "blocking_fail_closed": False,
                "counts": {
                    "llm": len(safe_findings),
                    "recovered": len(safe_findings),
                    "rejected": len(rejected),
                },
            },
        )
        db.commit()
        db.refresh(review)
        return ReviewRunResult(review, run.id, "success")
    raise RuntimeError("unreachable")


def _raw_review_text(data) -> str:
    """Complete provider payload, serialized without any length cap.

    `AgentRun.output` is a bounded slice; this is the unbounded audit copy.
    """
    import json

    try:
        return json.dumps(data, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        return str(data)


def _recovery_enabled() -> bool:
    from app.core.config import get_settings

    return bool(get_settings().review_reference_recovery)


def _record_rejection(db, run, reason: str) -> None:
    """IC-04: APPEND the rejection reason — never overwrite the original.

    The historical line `run.output = "..."` destroyed the provider's answer.
    Existing assertions check the reason is present, so appending keeps them
    passing while the raw answer survives in place (and, unbounded, in
    `review_raw_outputs`).
    """
    run.status = "failed"
    marker = "[review-semantic-rejection] "
    existing = run.output or ""
    if "Review semantic validation rejected" not in existing:
        run.output = f"{existing}\n{marker}{reason}".strip() if existing else reason
    db.commit()


def _stamp_provenance(db, review, *, review_type: str, score_basis: str | None,
                      recovery: dict) -> None:
    """Write `review_type` / `score_basis` / `review_recovery`.

    A partially recovered or fully deterministic review must never be presented
    as a complete LLM review, so the value is recorded at write time rather
    than inferred later.
    """
    review.review_type = review_type
    review.score_basis = score_basis
    review.review_recovery = recovery


# keep review_solution import used (evaluation may call it directly)
_ = review_solution

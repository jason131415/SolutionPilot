"""Full-pipeline workflow orchestrator (spec §14 Workflow layer).

Runs the solution engineering pipeline in dependency order:
requirement → clarification → risks → solution → ai_design → review → poc → delivery.

Each step goes through the Agent/Service layer and is independently audited
(AgentRun for agent-backed steps). A step failure is recorded and does not
abort the remaining steps (partial pipeline is still useful for review).

A11: gated (step-by-step) runs persist a WorkflowRun row; after each step the
run stops with status `awaiting_confirm` until the user advances it, and the
status/steps/results survive page refreshes.
"""
from __future__ import annotations

import logging
import time

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

DEFAULT_STEPS = [
    "requirement",
    "clarification",
    "risks",
    "solution",
    "ai_design",
    "review",
    "poc",
    "delivery",
]

# Steps that produce *formal* downstream results from the reviewed context.
# RC4-B1 P0-Q5: when the latest Review carries a blocking quality finding these
# must not run automatically — Review has to be able to stop the pipeline, not
# just comment on it.
GATED_DOWNSTREAM_STEPS = ("poc", "delivery")


def _step_funcs() -> dict:
    from app.agents.clarification_agent import run_clarification_agent
    from app.agents.requirement_agent import run_requirement_agent
    from app.agents.review_agent import run_review_agent
    from app.agents.solution_agent import run_solution_agent
    from app.services.ai_design_service import generate_ai_design
    from app.services.deliveries import generate_delivery
    from app.services.pocs import generate_poc
    from app.services.risks import generate_risks

    return {
        "requirement": run_requirement_agent,
        "clarification": run_clarification_agent,
        "risks": generate_risks,
        "solution": run_solution_agent,
        "ai_design": generate_ai_design,
        "review": run_review_agent,
        "poc": generate_poc,
        "delivery": generate_delivery,
    }


def _summary(step: str, res) -> str:
    if step == "requirement":
        return f"新增 {len(res.created)} 条需求（{res.status}）"
    if step == "clarification":
        return f"新增 {len(res.created)} 条澄清（{res.status}）"
    if step == "risks":
        return f"{len(res)} 条风险"
    if step == "solution":
        return (
            f"组件 {len(res['components'])} 个"
            f"（新增 {len(res['created_components'])}）"
        )
    if step == "ai_design":
        return f"{res.model_strategy or '—'} / {res.rag_strategy or '—'}"
    if step == "review":
        return f"评分 {res.review.overall_score}，findings {len(res.review.findings)} 条（{res.status}）"
    if step == "poc":
        return f"PoC + {len(res.get('test_cases', []))} 条用例"
    if step == "delivery":
        return f"WBS {len(res.wbs)} 条"
    return "ok"


def run_single_step(db: Session, project_id: str, step: str) -> dict:
    """Execute one pipeline step, returning {status, detail, elapsed_ms}."""
    funcs = _step_funcs()
    if step not in funcs:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown steps: {step}. Allowed: {','.join(DEFAULT_STEPS)}",
        )
    start = time.monotonic()

    def _failure(error_type: str, detail: str) -> dict:
        return {
            "status": "error",
            "error_type": error_type,
            "detail": detail[:200],
            "elapsed_ms": int((time.monotonic() - start) * 1000),
        }

    # P0-Q5: the review gate is evaluated *before* the generator runs, so a
    # blocked step never writes a contaminated downstream artifact (the service
    # layer enforces the same rule with a 409 for direct API calls).
    # R2-SOL-02 (F4) / Repair 02-C: the Solution context-integrity gate is an
    # independent deterministic dimension. Formal PoC / Delivery generation
    # requires a FULL or HUMAN_EDITED solution — PARTIAL / STALE (confirmed risk)
    # AND UNKNOWN (no provable complete-context link) are refused, so a solution
    # that cannot be shown to rest on the full requirements can never be released
    # just because review findings happen to pass. Draft documents remain
    # producible via their own (non-formal) path.
    if step in GATED_DOWNSTREAM_STEPS:
        from app.services.review_gate import gate_status

        gate = gate_status(db, project_id)
        if gate["blocked"]:
            first = gate["blockers"][0]
            return {
                "status": "blocked",
                "detail": (
                    f"已阻断：Review 存在 {len(gate['blockers'])} 项阻断性质量问题，"
                    f"未生成{ '交付计划' if step == 'delivery' else 'PoC' }。"
                    f"首个阻断项：[{first['severity']}] {first['title']}"
                ),
                "blockers": gate["blockers"][:5],
                "next_actions": gate["next_actions"],
                "elapsed_ms": int((time.monotonic() - start) * 1000),
            }
        if gate["formal_release_blocked"]:
            integrity = gate["solution_integrity"]
            if gate.get("semantic_blocked"):
                detail = (
                    "已阻断：关键需求实际义务承接未通过（"
                    f"{gate['solution_semantics']['state']}），请补齐承接证明后再生成正式结果。"
                )
            elif integrity["state"] == "UNKNOWN":
                detail = (
                    f"已阻断：当前方案无法证明基于完整上下文（UNKNOWN），"
                    f"未生成{'交付计划' if step == 'delivery' else 'PoC'}。"
                    "请重新运行 Solution 取得完整上下文证明（FULL）后再放行；"
                    "文档草稿仍可生成但强制待核对。"
                )
            elif integrity["state"] == "no_solution":
                detail = (
                    "已阻断：当前项目尚无方案蓝图（no_solution），"
                    f"未生成{'交付计划' if step == 'delivery' else 'PoC'}。"
                    "请先基于完整上下文生成 Solution 后再放行正式下游生成；"
                    "需求分析、Review 诊断与文档草稿仍可使用。"
                )
            else:
                detail = (
                    f"已阻断：Solution 上下文完整性为 {integrity['state']}，"
                    f"未生成{'交付计划' if step == 'delivery' else 'PoC'}。"
                    f"{integrity['reason']}"
                )
            return {
                "status": "blocked",
                "detail": detail,
                "solution_integrity": {
                    "state": integrity["state"],
                    "source": integrity["source"],
                    "reason": integrity["reason"],
                },
                "formally_releasable": gate["formally_releasable"],
                "solution_semantics": gate.get("solution_semantics"),
                "blockers": [],
                "next_actions": gate.get("semantic_next_actions", []) + gate["integrity_next_actions"],
                "elapsed_ms": int((time.monotonic() - start) * 1000),
            }

    try:
        res = funcs[step](db, project_id)
        return {
            "status": "ok",
            "detail": _summary(step, res),
            "elapsed_ms": int((time.monotonic() - start) * 1000),
        }
    # Sprint 30 阶段 1.3: every failure path below MUST roll back.
    #
    # This used to be a single bare `except Exception` with no rollback. Because
    # `run_pipeline` reuses one Session across all 8 steps, a DB error in step N
    # left the session in a failed state, so steps N+1..8 all died with an
    # unrelated `PendingRollbackError` — the reported cause pointed at the wrong
    # step. Rolling back keeps step isolation actually isolated.
    #
    # Failures are also no longer flattened into one opaque string: `error_type`
    # tells the caller whether this was an upstream LLM/agent fault (502 from the
    # agent layer), a database fault, or an unexpected bug.
    except HTTPException as exc:
        db.rollback()
        logger.warning(
            "pipeline step %r failed for project %s: HTTP %s %s",
            step, project_id, exc.status_code, exc.detail,
        )
        return _failure("agent", str(exc.detail))
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("pipeline step %r DB error for project %s", step, project_id)
        return _failure("database", str(exc))
    except Exception as exc:  # noqa: BLE001 - step isolation
        db.rollback()
        logger.exception("pipeline step %r crashed for project %s", step, project_id)
        return _failure("internal", str(exc))


def run_pipeline(
    db: Session, project_id: str, steps: list[str] | None = None
) -> dict:
    order = [s for s in (steps or DEFAULT_STEPS) if s in _step_funcs()]
    if not order:
        order = list(DEFAULT_STEPS)

    results: dict = {}
    failed = 0
    blocked = 0
    for step in order:
        result = run_single_step(db, project_id, step)
        results[step] = result
        if result["status"] == "error":
            failed += 1
        elif result["status"] == "blocked":
            blocked += 1
    if failed:
        overall = "partial"
    elif blocked:
        # P0-Q5: a blocked run is reported as blocked, never as completed —
        # the caller must not be told the pipeline produced valid results.
        overall = "blocked"
    else:
        overall = "completed"
    return {
        "project_id": project_id,
        "steps": results,
        "overall": overall,
    }


# ---- A11: gated (step-by-step) runs with persistent state -------------------


def _run_to_dict(run) -> dict:
    return {
        "id": run.id,
        "project_id": run.project_id,
        "mode": run.mode,
        "status": run.status,
        "current_step_index": run.current_step_index,
        "steps": list(run.steps or []),
        "step_results": dict(run.step_results or {}),
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "updated_at": run.updated_at.isoformat() if run.updated_at else None,
    }


def _current_step(run) -> str | None:
    steps = list(run.steps or [])
    if 0 <= run.current_step_index < len(steps):
        return steps[run.current_step_index]
    return None


def get_workflow_run(db: Session, project_id: str, run_id: str):
    from app.models.workflow_run import WorkflowRun

    run = db.scalar(
        select(WorkflowRun).where(
            WorkflowRun.id == run_id, WorkflowRun.project_id == project_id
        )
    )
    if run is None:
        raise HTTPException(status_code=404, detail="Workflow run not found")
    return run


def create_gated_run(
    db: Session, project_id: str, steps: list[str] | None = None
) -> dict:
    """Create a gated WorkflowRun for a first step that runs in the background.

    Sprint 50 (P0-4): the step execution used to happen synchronously in the
    request body (each step can run an LLM for tens of seconds — §5.9). The
    route now enqueues a background job; the run row exists here (status
    `running`, current_step_index 0) and `execute_gated_step` runs the step
    inside the job's own session.
    """
    from app.models.workflow_run import WorkflowRun

    funcs = _step_funcs()
    order = [s for s in (steps or DEFAULT_STEPS) if s in funcs]
    if not order:
        order = list(DEFAULT_STEPS)
    if not order:
        raise HTTPException(status_code=422, detail="No valid steps provided")

    run = WorkflowRun(
        project_id=project_id,
        mode="gated",
        status="running",
        current_step_index=0,
        steps=order,
        step_results={},
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return _run_to_dict(run)


def enqueue_gated_advance(db: Session, project_id: str, run_id: str) -> dict:
    """Transition a gated run to its next step (the LLM work happens later, in
    a background job). Returns {finished: bool} — finished means the last step
    was already confirmed and the run is `completed` with nothing to run."""
    run = get_workflow_run(db, project_id, run_id)
    # P0-Q5: a `blocked` run is a gate stop, not a failure — the user fixes the
    # review blocker and confirms again, so advancing from it is allowed (the
    # gate itself re-evaluates on the next step execution).
    if run.status not in ("awaiting_confirm", "blocked"):
        raise HTTPException(
            status_code=409,
            detail=f"Run is not awaiting confirmation (status={run.status})",
        )
    steps = list(run.steps or [])
    next_index = run.current_step_index + 1
    if next_index >= len(steps):
        run.status = "completed"
        run.current_step_index = len(steps) - 1
        db.commit()
        db.refresh(run)
        return {"finished": True}

    run.current_step_index = next_index
    run.status = "running"
    db.commit()
    db.refresh(run)
    return {"finished": False}


def execute_gated_step(db: Session, project_id: str, run_id: str) -> dict:
    """Run the gated run's current step (background job runner).

    `start` enqueues with current_step_index=0 and `advance` bumps it before
    enqueueing, so this function just executes the current step and moves the
    run to awaiting_confirm/completed. Guarded: a run already `completed`
    (final-advance edge, or a duplicate job) is a no-op.
    """
    run = get_workflow_run(db, project_id, run_id)
    if run.status == "completed":
        return _run_to_dict(run)

    step = _current_step(run)
    if step is None:
        raise RuntimeError(f"pipeline run {run.id} has no current step")
    results = dict(run.step_results or {})
    result = run_single_step(db, project_id, step)
    results[step] = result
    run.step_results = results
    if result["status"] == "blocked":
        # P0-Q5: surface the stop on the run itself so the UI can show
        # "blocked / needs action" instead of a fabricated completion.
        run.status = "blocked"
    else:
        last = run.current_step_index >= len(list(run.steps or [])) - 1
        run.status = "completed" if last else "awaiting_confirm"
    db.commit()
    db.refresh(run)
    return _run_to_dict(run)


def list_workflow_runs(db: Session, project_id: str, limit: int = 10) -> list[dict]:
    from app.models.workflow_run import WorkflowRun

    rows = list(
        db.scalars(
            select(WorkflowRun)
            .where(WorkflowRun.project_id == project_id)
            .order_by(WorkflowRun.created_at.desc())
            .limit(limit)
        ).all()
    )
    return [_run_to_dict(r) for r in rows]

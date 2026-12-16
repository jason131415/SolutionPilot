"""Workflow orchestration endpoints (spec §14)."""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_accessible_project, require_project_editor
from app.core.database import get_db
from app.models.project import Project
from app.schemas.background_job import JobCreated
from app.workflows.pipeline import (
    DEFAULT_STEPS,
    create_gated_run,
    enqueue_gated_advance,
    list_workflow_runs,
)
from app.api.routes.jobs import submit_job

router = APIRouter(prefix="/projects/{project_id}", tags=["workflow"])


def _parse_steps(steps: str | None) -> list[str] | None:
    step_list = [s.strip() for s in steps.split(",") if s.strip()] if steps else None
    unknown = set(step_list or []) - set(DEFAULT_STEPS)
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown steps: {sorted(unknown)}. Allowed: {','.join(DEFAULT_STEPS)}",
        )
    return step_list


@router.post(
    "/workflow/run",
    response_model=JobCreated,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Run full solution pipeline in the background (Sprint 38 async)",
)
async def run_workflow(
    steps: str | None = Query(
        default=None, description="Comma-separated step subset, e.g. requirement,solution"
    ),
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> JobCreated:
    return await submit_job(db, project.id, "workflow_run", {"steps": _parse_steps(steps)})


# ---- A11: gated (step-by-step) runs with persistent state -------------------


@router.post(
    "/workflow/start",
    response_model=JobCreated,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start a gated pipeline run (first step runs in the background)",
)
async def start_workflow(
    steps: str | None = Query(
        default=None, description="Comma-separated step subset, e.g. requirement,solution"
    ),
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> JobCreated:
    # Sprint 50 (P0-4): the first step used to run synchronously in this
    # request (an LLM step can take tens of seconds, §5.9). Now it is a
    # background job; the caller polls /jobs/{id} and refreshes the gated run.
    run = create_gated_run(db, project.id, _parse_steps(steps))
    return await submit_job(db, project.id, "workflow_gated", {"run_id": run["id"]})


@router.post(
    "/workflow/runs/{run_id}/advance",
    response_model=JobCreated,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Confirm current step and run the next one in the background (A11)",
)
async def advance_workflow(
    run_id: str,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> JobCreated:
    # Sprint 50 (P0-4): async like start. The final confirm (no steps left)
    # finishes synchronously with an already-completed job payload.
    info = enqueue_gated_advance(db, project.id, run_id)
    if info["finished"]:
        return JobCreated(job_id="", status="completed")
    return await submit_job(db, project.id, "workflow_gated", {"run_id": run_id})


@router.get(
    "/workflow/runs",
    summary="List persistent workflow runs for a project (A11)",
)
def workflow_runs(
    limit: int = Query(default=10, ge=1, le=50),
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> list[dict]:
    return list_workflow_runs(db, project.id, limit=limit)

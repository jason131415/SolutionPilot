"""Background job endpoints (Sprint 38)."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_accessible_project, require_project_editor
from app.core.database import get_db
from app.models.project import Project
from app.schemas.background_job import JobCreated, JobRead
from app.services import jobs as jobs_service

router = APIRouter(prefix="/projects/{project_id}/jobs", tags=["jobs"])


@router.get(
    "",
    response_model=list[JobRead],
    summary="List recent background jobs for a project (Sprint 38)",
)
def list_jobs(
    limit: int = Query(default=10, ge=1, le=50),
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> list:
    return jobs_service.list_jobs(db, project.id, limit=limit)


@router.get(
    "/{job_id}",
    response_model=JobRead,
    summary="Get a background job's status (poll from the frontend)",
)
def get_job(
    job_id: str,
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
):
    job = jobs_service.get_job(db, project.id, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


async def submit_job(
    db: Session, project_id: str, job_type: str, payload: dict
) -> JobCreated:
    """Create a pending job, kick the process-local executor, return 202 payload.

    Must run on the event loop (async route) — sync routes run on a thread pool
    where `asyncio.create_task` has no running loop.

    Sprint 48: `create_job` enforces admission caps (429 beyond them), and the
    kick goes through `jobs_service.kick`, which keeps a strong reference to
    the task — a bare `asyncio.create_task(...)` can be garbage-collected
    mid-flight, cancelling the job and stranding its row at `running`.
    """
    job = jobs_service.create_job(db, project_id, job_type, payload)
    jobs_service.kick(job.id)
    return JobCreated(job_id=job.id, status=job.status)

@router.post('/{job_id}/cancel')
def cancel_job(job_id: str, project: Project = Depends(require_project_editor), db: Session = Depends(get_db)):
    from sqlalchemy import select
    from app.models.background_job import BackgroundJob
    job=db.scalar(select(BackgroundJob).where(BackgroundJob.id==job_id,BackgroundJob.project_id==project.id).with_for_update())
    if not job:
        raise HTTPException(404,'任务不存在')
    if job.job_type != 'solution_generate':
        raise HTTPException(409,'此操作仅支持尚未开始的方案生成任务')
    if job.status!='pending':
        raise HTTPException(409,'仅允许取消尚未开始的任务；执行中不强行中断，避免部分提交，请等待结束后恢复版本')
    job.status='failed'
    job.error='用户取消，未开始执行'
    job.message='已取消'
    db.commit()
    return {'cancelled':job.id}

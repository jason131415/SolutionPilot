"""Background job service (Sprint 38 — long-running task async-ification).

Design:
- Jobs persist in `background_jobs`; a POST creates a pending row, returns
  202 + job_id immediately, and the caller polls GET /jobs/{id}.
- Execution is process-local: `run_job_async` dispatches the sync executor
  (which opens its own SessionLocal) to the anyio thread pool via
  `asyncio.to_thread`, so the event loop never blocks.
- Restart safety: `interrupt_stale_jobs` (startup) flips `running` -> `interrupted`
  so a crashed process never leaves a zombie "running" row. Since Sprint 48 it
  also flips `pending` rows: at startup no dispatcher task can exist, so a
  pending row is by definition orphaned by the dead process.
- Bounds (Sprint 48, P1-10): admission control at submit (per-project and
  global active caps -> 429) plus an executor semaphore. Before this, every
  POST spawned an executor unconditionally — N concurrent jobs each held one
  pool connection for their whole LLM-driven lifetime, and ~40 of them starved
  every plain web request off the pool.
"""
import asyncio
import logging
from collections.abc import Callable
from typing import cast

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.background_job import BackgroundJob

logger = logging.getLogger(__name__)

# job_type -> (label, runner) registry
_JOB_RUNNERS: dict[str, tuple[str, Callable[..., dict]]] = {}


def register_runner(job_type: str, label: str, runner: Callable[..., dict]) -> None:
    _JOB_RUNNERS[job_type] = (label, runner)


# ---- persistence ------------------------------------------------------------


def count_active_jobs(db: Session, project_id: str | None = None) -> int:
    """Active = pending + running (both hold a future/current executor slot)."""
    q = select(func.count(BackgroundJob.id)).where(
        BackgroundJob.status.in_(("pending", "running"))
    )
    if project_id is not None:
        q = q.where(BackgroundJob.project_id == project_id)
    return int(db.scalar(q) or 0)


def create_job(db: Session, project_id: str, job_type: str, payload: dict) -> BackgroundJob:
    """Create a pending job after admission control (Sprint 48, P1-10).

    The caps are a throttle, not an authorization check: two concurrent
    submits can both pass the count and momentarily exceed the cap by one —
    the executor semaphore remains the hard bound on actual concurrency.
    """
    settings = get_settings()
    if count_active_jobs(db, project_id) >= settings.job_max_active_per_project:
        raise HTTPException(
            status_code=429,
            detail=(
                f"本项目已有 {settings.job_max_active_per_project} 个进行中的后台任务，"
                "请等待完成后再提交"
            ),
        )
    if count_active_jobs(db) >= settings.job_max_pending_global:
        raise HTTPException(
            status_code=429, detail="后台任务队列已满，请稍后重试"
        )
    job = BackgroundJob(project_id=project_id, job_type=job_type, payload=payload)
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def get_job(db: Session, project_id: str, job_id: str) -> BackgroundJob | None:
    return db.scalar(
        select(BackgroundJob).where(
            BackgroundJob.id == job_id,
            BackgroundJob.project_id == project_id,
        )
    )


def list_jobs(db: Session, project_id: str, limit: int = 10) -> list[BackgroundJob]:
    return list(
        db.scalars(
            select(BackgroundJob)
            .where(BackgroundJob.project_id == project_id, BackgroundJob.job_type != "solution_snapshot")
            .order_by(BackgroundJob.created_at.desc())
            .limit(limit)
        )
    )


def job_to_dict(job: BackgroundJob) -> dict:
    return {
        "id": job.id,
        "project_id": job.project_id,
        "job_type": job.job_type,
        "status": job.status,
        "progress": job.progress,
        "message": job.message,
        "error": job.error,
        "result": job.result,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "updated_at": job.updated_at.isoformat() if job.updated_at else None,
    }


def interrupt_stale_jobs() -> int:
    """Startup hook: flip `running`/`pending` rows left by a crash to `interrupted`.

    Sprint 48 (P1-11) added `pending`: at startup no dispatcher task can exist
    (single-worker process), so a pending row was queued by the dead process
    and would otherwise sit forever — the frontend polls it indefinitely.
    """
    with SessionLocal() as db:
        res = db.execute(
            update(BackgroundJob)
            .where(BackgroundJob.status.in_(("running", "pending")))
            .values(status="interrupted", message="服务重启中断")
        )
        db.commit()
        return int(cast(CursorResult, res).rowcount or 0)


# ---- executor ---------------------------------------------------------------

# Strong references to in-flight tasks (Sprint 48, P1-10). The event loop only
# holds weak refs to tasks: a fire-and-forget `asyncio.create_task(...)` whose
# result nobody keeps can be garbage-collected mid-flight, cancelling the job
# and stranding its row at `running`.
_IN_FLIGHT: set[asyncio.Task] = set()
# Hard bound on simultaneous executions; created lazily so import order and
# test overrides of settings both work. Each running job holds one pool
# connection for its whole lifetime — this semaphore is what keeps job load
# from starving ordinary requests off the pool.
_EXECUTOR_SLOTS: asyncio.Semaphore | None = None


def _executor_slots() -> asyncio.Semaphore:
    global _EXECUTOR_SLOTS
    if _EXECUTOR_SLOTS is None:
        _EXECUTOR_SLOTS = asyncio.Semaphore(get_settings().job_max_concurrency)
    return _EXECUTOR_SLOTS


def kick(job_id: str) -> None:
    """Spawn the dispatcher task and KEEP a strong reference to it.

    Must run on the event loop (async route). The done callback also surfaces
    exceptions that escaped every inner guard — a task that dies silently is
    how jobs get stuck.
    """
    task = asyncio.create_task(run_job_async(job_id))
    _IN_FLIGHT.add(task)

    def _done(t: asyncio.Task) -> None:
        _IN_FLIGHT.discard(t)
        if not t.cancelled() and t.exception() is not None:
            logger.error("job task %s died: %s", job_id, t.exception())

    task.add_done_callback(_done)


def _execute_job(job_id: str) -> None:
    """Run a job to completion in a fresh session (sync; called from a thread).

    Nothing escapes this function (Sprint 48, P1-11): the pre-section used to
    sit outside any guard — a transient DB failure on `SessionLocal()`/`get`/
    `commit` propagated out and stranded the row at `pending` forever (no path
    re-dispatches pending rows). Now a pre-dispatch failure marks the job
    `failed` in a fresh session; anything beyond that is logged, and the
    startup sweep owns the residue.
    """
    try:
        with SessionLocal() as db:
            try:
                job = db.scalar(select(BackgroundJob).where(BackgroundJob.id == job_id).with_for_update())
                if job is None:
                    logger.warning("job %s not found", job_id)
                    return
                if job.status not in ("pending", "interrupted"):
                    return  # already running / completed / failed — no double dispatch
                job.status = "running"
                job.message = "执行中"
                db.commit()
            except Exception as exc:  # noqa: BLE001 — mark failed in a fresh session
                logger.exception("job %s failed before dispatch", job_id)
                _mark_failed_fresh_session(job_id, exc)
                return

            try:
                entry = _JOB_RUNNERS.get(job.job_type)
                if entry is None:
                    raise RuntimeError(f"未知任务类型: {job.job_type}")
                label, runner = entry
                result = runner(db, job.project_id, job.payload, _progress(db, job, label))
                job.result = result
                job.status = "completed"
                job.progress = 100
                job.message = "完成"
            except Exception as exc:  # noqa: BLE001 — any failure lands as `failed`
                db.rollback()
                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}"[:2000]
                logger.warning("job %s failed: %s", job_id, job.error)
            db.commit()
    except Exception:  # noqa: BLE001 — e.g. SessionLocal itself is broken (DB down)
        logger.exception("job %s executor crashed before it could mark anything", job_id)


def _mark_failed_fresh_session(job_id: str, exc: Exception) -> None:
    """Best-effort `failed` marking when the main session is unusable.

    If the DB itself is down this fails too — logged, and the startup sweep
    (`interrupt_stale_jobs`) remains the net that catches the residue.
    """
    try:
        with SessionLocal() as db:
            job = db.get(BackgroundJob, job_id)
            if job is not None and job.status in ("pending", "interrupted"):
                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}"[:2000]
                db.commit()
    except Exception:  # noqa: BLE001
        logger.exception("job %s could not be marked failed", job_id)


def _progress(db: Session, job: BackgroundJob, label: str):
    """Return a callback `(done, total, phase)` that persists progress."""

    def update_progress(done: int, total: int, phase: str) -> None:
        job.progress = min(99, round(done * 100 / max(total, 1))) if total else 99
        job.message = f"{label}：{phase}（{done}/{total}）"[:190]
        db.commit()

    return update_progress


async def run_job_async(job_id: str) -> None:
    """Dispatch a job to the thread pool (fire-and-forget from routes).

    Sprint 48 (P1-10): execution is bounded by the executor semaphore —
    submissions beyond `job_max_concurrency` wait here (status stays
    `pending`) instead of each grabbing a pool connection at once.
    """
    try:
        async with _executor_slots():
            await asyncio.to_thread(_execute_job, job_id)
    except Exception:  # noqa: BLE001 — last-resort guard, row already marked failed
        logger.exception("job %s crashed outside executor", job_id)


# ---- job runners ------------------------------------------------------------


def _workflow_runner(db, project_id: str, payload: dict, progress) -> dict:
    from app.workflows.pipeline import DEFAULT_STEPS, run_single_step

    steps = payload.get("steps") or list(DEFAULT_STEPS)
    results: dict = {}
    failed = 0
    total = len(steps)
    for i, step in enumerate(steps, 1):
        results[step] = run_single_step(db, project_id, step)
        if results[step]["status"] == "error":
            failed += 1
        progress(i, total, f"步骤 {step}")
    return {
        "project_id": project_id,
        "steps": results,
        "overall": "completed" if failed == 0 else "partial",
    }


def _documents_runner(db, project_id: str, payload: dict, progress) -> dict:
    from app.services import documents as docs

    doc_types = payload.get("doc_types") or []
    if not doc_types:
        raise ValueError("doc_types 不能为空")
    generated: list[dict] = []
    from app.schemas.document import DocumentGenerate

    batch_source_hash = docs.compute_source_fingerprint(db, project_id)

    for i, doc_type in enumerate(doc_types, 1):
        if docs.compute_source_fingerprint(db, project_id) != batch_source_hash:
            raise ValueError("批量生成期间源数据已变化，请重新生成")
        doc = docs.generate_document(
            db, project_id, DocumentGenerate(doc_type=doc_type),
            expected_source_hash=batch_source_hash,
        )
        generated.append(
            {
                "id": doc.id,
                "doc_type": doc.doc_type,
                "title": doc.title,
                "verification_status": doc.verification_status,
            }
        )
        progress(i, len(doc_types), f"生成 {doc_type}")
    return {"project_id": project_id, "generated": generated}


def _gated_step_runner(db, project_id: str, payload: dict, progress) -> dict:
    """Sprint 50 (P0-4): one gated pipeline step, executed off the request.

    The run's state transition (current_step_index / awaiting_confirm) happens
    in `execute_gated_step` inside this job's own session.
    """
    from app.workflows.pipeline import execute_gated_step

    return execute_gated_step(db, project_id, payload["run_id"])


register_runner("workflow_run", "全流程", _workflow_runner)
register_runner("workflow_gated", "流水线步骤", _gated_step_runner)
register_runner("documents_generate", "文档生成", _documents_runner)


def _solution_runner(db, project_id, payload, progress):
    from app.services.solution_history import save
    from app.agents.solution_agent import run_solution_agent
    from app.models.agent_run import AgentRun
    snapshot_id = save(db, project_id, '生成前自动快照')
    db.commit()
    phase = '生成前快照已保存' if snapshot_id else '无已有方案，无需保存快照'
    progress(1, 3, phase + '；开始生成（期间保持本阶段，不模拟细分进度）')
    result = run_solution_agent(db, project_id, rebuild=bool(payload.get('rebuild')))
    runs = list(db.scalars(select(AgentRun).where(AgentRun.project_id == project_id).order_by(AgentRun.created_at.desc()).limit(3)))
    progress(2, 3, '生成已返回，记录结果；发布资格需另行核验')
    return {'snapshot_id':snapshot_id,'blueprint_id':result['blueprint'].id,'component_count':len(result['components']),
            'provider':get_settings().llm_provider,'runs':[{'id':r.id,'status':r.status} for r in runs]}

register_runner('solution_generate', '方案生成', _solution_runner)

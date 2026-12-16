"""RC4-A — project consistency / freshness endpoints.

GET  /projects/{id}/consistency         read-only freshness snapshot
POST /projects/{id}/consistency/recompute  enqueue the minimal pipeline suffix
                                          needed to restore consistency
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_accessible_project, require_project_editor
from app.api.routes.jobs import submit_job
from app.core.database import get_db
from app.models.project import Project
from app.schemas.background_job import JobCreated
from app.services import consistency as service

router = APIRouter(prefix="/projects/{project_id}/consistency", tags=["consistency"])


@router.get(
    "",
    summary="RC4: project-level consistency / freshness state",
)
def project_consistency(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> dict:
    return service.get_consistency(db, project.id)


@router.post(
    "/acknowledge-current",
    summary="RC4: editor explicitly confirms a human-edited blueprint remains current",
)
def acknowledge_current_solution(
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> dict:
    blueprint = service.acknowledge_human_edited_solution(db, project.id)
    return {
        "project_id": project.id,
        "module": "solution",
        "freshness_epoch": blueprint.freshness_epoch,
        "message": "已记录人工确认，当前方案按本轮项目上下文恢复为最新",
    }


@router.post(
    "/recompute",
    response_model=JobCreated,
    status_code=status.HTTP_202_ACCEPTED,
    summary="RC4: recompute the earliest impacted step and its downstream suffix",
)
async def recompute_impacted(
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> JobCreated:
    plan = service.plan_recompute(db, project.id)
    steps = plan["recompute_steps"]
    if not steps:
        # Only documents are impacted (or nothing is): documents keep their
        # own generation/confirmation flow, there is nothing for the pipeline
        # to rerun.
        if plan["stale_doc_types"]:
            raise HTTPException(
                status_code=409,
                detail="流水线产物均为最新，仅文档需要重新生成：请前往文档中心重算 "
                + "、".join(plan["stale_doc_labels"]),
            )
        raise HTTPException(status_code=409, detail="当前项目没有需要重新计算的下游结果")
    # Reuses the existing workflow_run background job — no new workflow engine.
    return await submit_job(db, project.id, "workflow_run", {"steps": steps})

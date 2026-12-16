from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_accessible_project, require_project_editor
from app.core.database import get_db
from app.models.project import Project
from app.schemas.solution import (
    ComponentCreate,
    ComponentRead,
    ComponentUpdate,
    SolutionBlueprintRead,
    SolutionBlueprintUpdate,
    SolutionGenerateRead,
    SolutionGenerateRequest,
    SolutionRead,
)
from app.services import solution as service
from app.models.solution_blueprint import SolutionBlueprint
from app.models.solution_component import SolutionComponent

router = APIRouter(prefix="/projects/{project_id}", tags=["solution"])


@router.post('/solution/generate-job', status_code=202)
async def generate_job(payload: SolutionGenerateRequest, project: Project = Depends(require_project_editor), db: Session = Depends(get_db)):
    from app.api.routes.jobs import submit_job
    from app.services.context_revision import lock_project_context
    from app.models.background_job import BackgroundJob
    from sqlalchemy import select
    from fastapi import HTTPException
    lock_project_context(db, project.id)
    if db.scalar(select(BackgroundJob.id).where(BackgroundJob.project_id==project.id, BackgroundJob.job_type=='solution_generate', BackgroundJob.status.in_(['pending','running']))):
        raise HTTPException(409,'已有方案生成任务，请查看结果后重试')
    return await submit_job(db, project.id, 'solution_generate', payload.model_dump())


@router.get('/solution/versions')
def versions(project: Project = Depends(get_accessible_project), db: Session = Depends(get_db)):
    from app.services.solution_history import history
    return history(db,project.id)


@router.post('/solution/versions/{version_id}/restore')
def restore_version(version_id: str, project: Project = Depends(require_project_editor), db: Session = Depends(get_db)):
    from app.services.solution_history import restore
    return restore(db,project.id,version_id)


@router.get(
    "/solution",
    response_model=SolutionRead,
    summary="Get solution blueprint with components (spec table 13)",
)
def get_solution(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> SolutionRead:
    bp = service.get_blueprint(db, project.id)
    return SolutionRead(
        blueprint=SolutionBlueprintRead.model_validate(bp) if bp else None,
        components=[
            ComponentRead.model_validate(c)
            for c in service.list_components(db, project.id)
        ],
    )


@router.post(
    "/solution/generate",
    response_model=SolutionGenerateRead,
    summary="Generate solution blueprint (spec table 13); body {\"rebuild\": true} 全量重建（清掉旧组件）",
)
def generate_solution(
    payload: SolutionGenerateRequest | None = None,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> SolutionGenerateRead:
    from app.agents.solution_agent import run_solution_agent

    result = run_solution_agent(db, project.id, rebuild=bool(payload and payload.rebuild))
    return SolutionGenerateRead(
        blueprint=result["blueprint"],
        components=result["components"],
        created_components=result["created_components"],
    )


@router.put(
    "/solution",
    response_model=SolutionBlueprintRead,
    summary="Update solution blueprint",
)
def update_solution(
    payload: SolutionBlueprintUpdate,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> SolutionBlueprint:
    return service.update_blueprint(db, project.id, payload)


@router.get(
    "/components", response_model=list[ComponentRead], summary="List components"
)
def list_components(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> list[SolutionComponent]:
    return service.list_components(db, project.id)


@router.post(
    "/components",
    response_model=ComponentRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create component",
)
def create_component(
    payload: ComponentCreate,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> SolutionComponent:
    return service.create_component(db, project.id, payload)


@router.put("/components/{component_id}", response_model=ComponentRead, summary="Update component")
def update_component(
    component_id: str,
    payload: ComponentUpdate,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> SolutionComponent:
    return service.update_component(db, project.id, component_id, payload)


@router.delete(
    "/components/{component_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete component",
)
def delete_component(
    component_id: str,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> Response:
    item = service.get_component(db, project.id, component_id)
    service.delete_component(db, item)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/solution/recovery")
def solution_recovery(project: Project = Depends(get_accessible_project), db: Session = Depends(get_db)) -> dict:
    from app.services.review_gate import gate_status
    from app.services.solution_semantics import read_dispositions
    from app.services.consistency import get_consistency
    bp = service.get_blueprint(db, project.id)
    return {"consistency": get_consistency(db, project.id), "gate": gate_status(db, project.id),
            "dispositions": read_dispositions(bp.solution_overview) if bp else []}

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import (
    get_accessible_project,
    get_current_user,
    require_project_editor,
    require_project_manager,
)
from app.core.database import get_db
from app.models.project import Project
from app.models.user import User
from app.schemas.agent_evaluation import AgentEvaluationRead, AgentEvaluationRequest
from app.schemas.agent_run import AgentRunRead
from app.schemas.llm_usage import LLMUsageRead
from app.schemas.requirement import RequirementRead
from app.services import agent_runs as service
from app.services import llm_usage as llm_usage_service
from app.models.agent_run import AgentRun
from app.models.requirement import Requirement

router = APIRouter(prefix="/projects/{project_id}", tags=["agents"])


@router.get(
    "/agent-runs",
    response_model=list[AgentRunRead],
    summary="List agent execution audit (spec §12.1)",
)
def list_agent_runs(
    limit: int = 50,
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> list[AgentRun]:
    return service.list_agent_runs(db, project.id, limit=min(max(limit, 1), 200))


@router.get(
    "/agent-runs/{run_id}",
    response_model=AgentRunRead,
    summary="Get agent run detail",
)
def get_agent_run(
    run_id: str,
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> AgentRun:
    run = service.get_agent_run(db, run_id)
    if run.project_id != project.id:
        raise HTTPException(status_code=404, detail="Agent run not found")
    return run


@router.post(
    "/agents/requirement/run",
    response_model=list[RequirementRead],
    summary="Run Requirement Agent (LLM-first, rule-engine fallback)",
)
def run_requirement_agent(
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> list[Requirement]:
    from app.agents.requirement_agent import run_requirement_agent as run_agent

    result = run_agent(db, project.id)
    return result.created


@router.post(
    "/agents/requirement/run/stream",
    summary="Run Requirement Agent with SSE streaming progress (Sprint 28 A5)",
)
def stream_run_requirement_agent(
    project: Project = Depends(require_project_editor),
    request: Request = None,  # type: ignore[assignment]  # FastAPI injects Request; None default is the standard pattern
) -> Response:
    """Streaming variant: `event: stage|delta|result|error` frames.

    - stage:  context / llm / repair / persist / fallback / done (+detail)
    - delta:  raw LLM text delta (only when LLM is configured)
    - result: {status: success|fallback|aborted, created: [ids], run_id, detail}
    - error:  fatal failure message

    Client disconnect cancels the run: the upstream LLM stream is aborted, the
    run is recorded as `aborted` and no requirements are persisted. The
    blocking endpoint above stays untouched.
    """
    from app.services.agent_stream import stream_requirement_agent

    return stream_requirement_agent(request, project.id)


@router.delete(
    "/agent-runs/{run_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete agent run",
)
def delete_agent_run(
    run_id: str,
    project: Project = Depends(require_project_manager),
    db: Session = Depends(get_db),
) -> Response:
    # Sprint 50 (P0-6): audit-trail deletion is manager-only now, and the
    # write lives in the service layer (routes must not touch the session).
    service.delete_agent_run(db, project.id, run_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/agents/evaluate",
    response_model=AgentEvaluationRead,
    summary="Evaluate agents against gold fixtures (spec §19-21)",
)
def evaluate_agents(
    payload: AgentEvaluationRequest,
    user: User = Depends(get_current_user),
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> AgentEvaluationRead:
    from app.agents import evaluation

    result = evaluation.evaluate_agents(
        db,
        project.id,
        user,
        fixture=payload.fixture,
        gold_requirements=payload.gold_requirements,
        gold_clarifications=payload.gold_clarifications,
        gold_risks=payload.gold_risks,
    )
    return AgentEvaluationRead(**result)


@router.get(
    "/agents/evaluation-fixtures",
    response_model=list[str],
    summary="List available evaluation fixtures (spec §19)",
)
def list_fixtures(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> list[str]:
    from app.agents import evaluation

    return evaluation.list_fixtures()


@router.get(
    "/agents/usage",
    response_model=LLMUsageRead,
    summary="Aggregate LLM usage for one project (spec §12.1)",
)
def project_llm_usage(
    days: int = Query(30, ge=1, le=365),
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> LLMUsageRead:
    return LLMUsageRead(
        **llm_usage_service.usage_summary(db, project_id=project.id, days=days)
    )

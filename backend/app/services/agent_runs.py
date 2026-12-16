from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.agent_run import AgentRun


def list_agent_runs(db: Session, project_id: str, limit: int = 50) -> list[AgentRun]:
    return list(
        db.scalars(
            select(AgentRun)
            .where(AgentRun.project_id == project_id)
            .order_by(AgentRun.created_at.desc())
            .limit(limit)
        ).all()
    )


def get_agent_run(db: Session, run_id: str) -> AgentRun:
    run = db.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Agent run not found")
    return run


def delete_agent_run(db: Session, project_id: str, run_id: str) -> None:
    """Delete an AgentRun audit row.

    Sprint 50 (P0-6): the write used to live in the route (the only §2
    violation in routes/) and was gated on `require_project_editor`. AgentRun
    rows are the LLM audit trail (spec §12.1) — deleting them is a
    record-tampering action, so the route now requires project_manager and the
    delete itself lives here like every other service.
    """
    run = get_agent_run(db, run_id)
    if run.project_id != project_id:
        raise HTTPException(status_code=404, detail="Agent run not found")
    db.delete(run)
    db.commit()

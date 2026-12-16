from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_accessible_project, require_project_editor
from app.core.database import get_db
from app.models.project import Project
from app.schemas.adr import ADRRead, ADRUpdate, TraceabilityResponse
from app.services import adrs as service
from app.services import traceability as trace
from app.services import coverage
from app.models.adr import ArchitectureDecision

router = APIRouter(prefix="/projects/{project_id}", tags=["adr"])


@router.get(
    "/adrs",
    response_model=list[ADRRead],
    summary="List architecture decision records (spec §13.1)",
)
def list_adrs(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> list[ArchitectureDecision]:
    return service.list_adrs(db, project.id)


@router.post(
    "/adrs/generate",
    response_model=list[ADRRead],
    status_code=status.HTTP_201_CREATED,
    summary="Generate ADRs from AI Design (spec §13.1)",
)
def generate_adrs(
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> list[ArchitectureDecision]:
    return service.generate_adrs(db, project.id)


@router.get(
    "/adrs/{adr_id}",
    response_model=ADRRead,
    summary="Get ADR",
)
def get_adr(
    adr_id: str,
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> ArchitectureDecision:
    return service.get_adr(db, project.id, adr_id)


@router.put(
    "/adrs/{adr_id}",
    response_model=ADRRead,
    summary="Update ADR",
)
def update_adr(
    adr_id: str,
    payload: ADRUpdate,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> ArchitectureDecision:
    return service.update_adr(db, project.id, adr_id, payload)


@router.post(
    "/adrs/{adr_id}/accept",
    response_model=ADRRead,
    summary="Accept ADR",
)
def accept_adr(
    adr_id: str,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> ArchitectureDecision:
    return service.update_adr(db, project.id, adr_id, ADRUpdate(status="accepted"))


@router.delete(
    "/adrs/{adr_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete ADR",
)
def delete_adr(
    adr_id: str,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> Response:
    service.delete_adr(db, project.id, adr_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/traceability",
    response_model=TraceabilityResponse,
    summary="Full-chain traceability (spec §13)",
)
def get_traceability(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> TraceabilityResponse:
    return trace.build_traceability(db, project.id)


@router.get(
    "/traceability/coverage",
    summary="Requirement coverage dispositions + P0/P1 gate (RC4-B1 P0-Q4)",
)
def get_coverage(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> dict:
    """Every requirement's coverage target, evidence and the P0/P1 gate number.

    Coverage answers "has this requirement been explicitly dispositioned?" —
    with which downstream artifact and why — rather than "does it carry a
    component id". See app.services.coverage.
    """
    return coverage.coverage_report(db, project.id)

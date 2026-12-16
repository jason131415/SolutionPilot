from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_accessible_project, require_project_editor
from app.core.database import get_db
from app.models.project import Project
from app.schemas.poc import (
    PoCListResponse,
    PoCRead,
    PoCResponse,
    PoCUpdate,
    TestCaseCreate,
    TestCaseRead,
    TestCaseUpdate,
)
from app.services import pocs as service
from app.models.poc import PoC
from app.models.poc import PoCTestCase

router = APIRouter(prefix="/projects/{project_id}/poc", tags=["poc"])


@router.get(
    "",
    response_model=PoCListResponse,
    summary="Get PoC design with test cases (spec table 13)",
)
def get_poc(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> PoCListResponse:
    poc = service.get_poc(db, project.id)
    return PoCListResponse(
        poc=PoCRead.model_validate(poc) if poc else None,
        test_cases=[
            TestCaseRead.model_validate(tc)
            for tc in service.list_test_cases(db, project.id)
        ],
    )


@router.post(
    "/generate",
    response_model=PoCResponse,
    summary="Generate PoC design (spec §11.1, table 13)",
)
def generate_poc(
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> PoCResponse:
    result = service.generate_poc(db, project.id)
    return PoCResponse(poc=result["poc"], test_cases=result["test_cases"])


@router.put("", response_model=PoCRead, summary="Update PoC design")
def update_poc(
    payload: PoCUpdate,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> PoC:
    return service.update_poc(db, project.id, payload)


@router.post(
    "/test-cases",
    response_model=TestCaseRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a test case",
)
def create_test_case(
    payload: TestCaseCreate,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> PoCTestCase:
    return service.create_test_case(db, project.id, payload)


@router.put("/test-cases/{tc_id}", response_model=TestCaseRead, summary="Update test case")
def update_test_case(
    tc_id: str,
    payload: TestCaseUpdate,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> PoCTestCase:
    return service.update_test_case(db, project.id, tc_id, payload)


@router.delete(
    "/test-cases/{tc_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete test case",
)
def delete_test_case(
    tc_id: str,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> Response:
    service.delete_test_case(db, project.id, tc_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

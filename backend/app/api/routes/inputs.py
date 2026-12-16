from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session

from app.api.deps import get_accessible_project, require_project_editor, get_current_user
from app.models.user import User
from app.core.database import get_db
from app.models.project import Project
from app.schemas.customer_input import CustomerInputCreate, CustomerInputRead, CustomerInputUpdate
from app.services import inputs as service
from app.models.customer_input import CustomerInput

router = APIRouter(prefix="/projects/{project_id}/inputs", tags=["inputs"])

# Read granularity for uploads. Bounded so the size guard fires while the body
# is still arriving (see _read_capped).
_UPLOAD_CHUNK_BYTES = 64 * 1024


async def _read_capped(file: UploadFile, limit: int) -> bytes:
    """Drain an upload in chunks, aborting the moment it exceeds `limit`.

    Sprint 32: this used to be a bare `await file.read()`, which materialises the
    whole body as a single bytes object — a 2 GB upload became a 2 GB allocation
    (multiplied by however many uploads were in flight). The size check lived in
    the service and therefore only ran *after* that allocation. Chunked reading
    moves the guard in front of it.

    The disk half of the same problem is handled earlier and cannot be handled
    here: Starlette spools file parts to a temp file during multipart parsing,
    which completes before this handler runs. See core/body_limit.py.
    """
    buf = bytearray()
    while True:
        chunk = await file.read(_UPLOAD_CHUNK_BYTES)
        if not chunk:
            break
        if len(buf) + len(chunk) > limit:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"File exceeds {limit // (1024 * 1024)} MB limit",
            )
        buf.extend(chunk)
    return bytes(buf)


@router.get("", response_model=list[CustomerInputRead], summary="List customer inputs")
def list_inputs(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> list[CustomerInput]:
    return service.list_inputs(db, project.id)


@router.post(
    "",
    response_model=CustomerInputRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create text input",
)
def create_text_input(
    payload: CustomerInputCreate,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> CustomerInput:
    return service.create_text_input(db, project.id, payload)


@router.post(
    "/files",
    response_model=CustomerInputRead,
    status_code=status.HTTP_201_CREATED,
    summary="Upload and parse a document (PDF/DOCX/TXT/MD)",
)
async def upload_file(
    file: UploadFile = File(...),
    source: str = Form("customer"),
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> CustomerInput:
    data = await _read_capped(file, service.MAX_UPLOAD_BYTES)
    return service.create_file_input(
        db, project.id, file.filename or "untitled", data, source
    )


@router.post("/matrix")
async def matrix_upload(
    file: UploadFile = File(...), mapping: str = Form(""),
    project: Project = Depends(require_project_editor),
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
) -> dict:
    import json
    from app.services import matrix_import
    data = await _read_capped(file, service.MAX_UPLOAD_BYTES)
    try:
        if not mapping:
            return matrix_import.parse(file.filename or '', data)
        return matrix_import.import_matrix(db, project.id, file.filename or '', data, json.loads(mapping), user.id)
    except HTTPException:
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(422, '矩阵解析失败，请检查文件格式、编码和字段映射') from exc


@router.get("/{input_id}", response_model=CustomerInputRead, summary="Get input")
def get_input(
    input_id: str,
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> CustomerInput:
    return service.get_input(db, project.id, input_id)


@router.put("/{input_id}", response_model=CustomerInputRead, summary="Update customer input")
def update_input(
    input_id: str,
    payload: CustomerInputUpdate,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> CustomerInput:
    return service.update_input(db, project.id, input_id, payload)


@router.delete(
    "/{input_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete input",
)
def delete_input(
    input_id: str,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> Response:
    item = service.get_input(db, project.id, input_id)
    service.delete_input(db, item)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

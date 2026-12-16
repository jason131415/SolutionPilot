from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_accessible_project, require_project_editor, get_current_user
from app.api.routes.jobs import submit_job
from app.core.database import get_db
from app.models.project import Project
from app.models.user import User
from app.services import document_editing
from app.schemas.background_job import JobCreated
from app.schemas.document import DocumentEdit, DocumentBatchGenerate, DocumentGenerate, DocumentListRead, DocumentRead
from app.services import documents as service

router = APIRouter(prefix="/projects/{project_id}/documents", tags=["documents"])


@router.get(
    "",
    response_model=list[DocumentListRead],
    summary="List generated documents (spec §11.3)",
)
def list_documents(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> list[dict]:
    docs = service.list_documents(db, project.id)
    current_hash = service.compute_source_fingerprint(db, project.id)
    confirmation = service.confirmation_summary(db, project.id)
    return [
        {
            "id": d.id,
            "project_id": d.project_id,
            "doc_type": d.doc_type,
            "title": d.title,
            "source_type": d.source_type,
            "source_hash": d.source_hash,
            # Repair F2: 呈现层只读降级——当前 Solution 完整性不足时，历史
            # verified 文档在列表中呈现为待核对（行内状态不改写）。
            "verification_status": eff_status,
            "version": getattr(d, "version", None) or "1.0",
            "missing_facts": facts + [f["fact"] for f in eff_facts],
            "missing_targets": targets + [f["target"] for f in eff_facts],
            "stale": bool(d.source_hash) and d.source_hash != current_hash,
            "confirmation": confirmation,
            "created_at": d.created_at,
        }
        for d in docs
        for facts, targets in [service._split_missing(d.missing_facts)]
        for eff_status, eff_facts, _state in [
            service.effective_verification_status(db, project.id, d)
        ]
    ]


@router.post(
    "/generate",
    response_model=DocumentRead,
    status_code=status.HTTP_201_CREATED,
    summary="Generate a single document synchronously (spec §11.3)",
)
def generate_document(
    payload: DocumentGenerate,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> dict:
    doc = service.generate_document(db, project.id, payload)
    facts, targets = service._split_missing(doc.missing_facts)
    return {
        "id": doc.id,
        "project_id": doc.project_id,
        "doc_type": doc.doc_type,
        "title": doc.title,
        "content": doc.content,
        "source_type": doc.source_type,
        "source_hash": doc.source_hash,
        "verification_status": doc.verification_status,
        "version": getattr(doc, "version", None) or "1.0",
        "missing_facts": facts,
        "missing_targets": targets,
        "confirmation": service.confirmation_summary(db, project.id),
        "created_at": doc.created_at,
    }


@router.post(
    "/generate-batch",
    response_model=JobCreated,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Generate several document types in the background (Sprint 38 async)",
)
async def generate_documents_batch(
    payload: DocumentBatchGenerate,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> JobCreated:
    if not payload.doc_types:
        raise HTTPException(status_code=422, detail="doc_types 不能为空")
    for doc_type in payload.doc_types:
        try:
            service.validate_doc_type(doc_type)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    # P0-Q5: surface the review gate synchronously (409) instead of burying it
    # in an async job failure — the batch is a formal downstream deliverable.
    # R2-SOL-02 (F4): integrity 不在此处阻断文档生成（草稿仍可产生），每份文档
    # 的 needs_review 状态由 generate_document 内部按完整性强制。
    from app.services.review_gate import require_no_blocking_review

    require_no_blocking_review(
        db, project.id, "文档批量生成", check_solution_integrity=False
    )
    return await submit_job(
        db, project.id, "documents_generate", {"doc_types": payload.doc_types}
    )


@router.post(
    "/purge-old-versions",
    summary="Delete all but the newest version per doc_type (Sprint 61)",
)
def purge_old_document_versions(
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> dict:
    return service.purge_old_versions(db, project.id)


@router.get(
    "/package",
    summary="Generate missing docs and bundle all deliverables into a ZIP",
)
def package_deliverables(
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> Response:
    payload, _manifest = service.package_deliverables(db, project.id)
    from urllib.parse import quote

    filename = f"SolutionPilot_Deliverables_{project.name.replace(' ', '_')}.zip"
    # The plain `filename=` value must stay latin-1 safe; the UTF-8 original is
    # carried by `filename*=`, which browsers prefer.
    ascii_filename = filename.encode("ascii", "ignore").decode() or "deliverables.zip"
    return Response(
        content=payload,
        media_type="application/zip",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{ascii_filename}"; '
                f"filename*=UTF-8''{quote(filename, safe='')}"
            ),
            "X-Package-Manifest-Location": "manifest.json",
        },
    )


@router.put("/{doc_id}", response_model=DocumentRead)
def edit_document(doc_id: str, payload: DocumentEdit,
                  project: Project = Depends(require_project_editor),
                  user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return document_editing.save(db, project.id, doc_id, payload.content, user.id, payload.source_hash)


@router.post("/{doc_id}/verify", response_model=DocumentRead)
def verify_document(doc_id: str, project: Project = Depends(require_project_editor),
                    db: Session = Depends(get_db)):
    return document_editing.verify(db, project.id, doc_id)


@router.get("/{doc_id}", response_model=DocumentRead, summary="Get document content")
def get_document(
    doc_id: str,
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> dict:
    doc = service.get_document(db, doc_id)
    if doc.project_id != project.id:
        raise HTTPException(status_code=404, detail="Document not found")
    facts, targets = service._split_missing(doc.missing_facts)
    eff_status, eff_facts, _state = service.effective_verification_status(
        db, doc.project_id, doc
    )
    return {
        "id": doc.id,
        "project_id": doc.project_id,
        "doc_type": doc.doc_type,
        "title": doc.title,
        "content": doc.content,
        "source_type": doc.source_type,
        "source_hash": doc.source_hash,
        # Repair F2: 读取路径同样叠加当前完整性的只读降级。
        "verification_status": eff_status,
        "version": getattr(doc, "version", None) or "1.0",
        "missing_facts": facts + [f["fact"] for f in eff_facts],
        "missing_targets": targets + [f["target"] for f in eff_facts],
        "confirmation": service.confirmation_summary(db, project.id),
        "created_at": doc.created_at,
    }


@router.get(
    "/{doc_id}/export",
    summary="Export document as markdown / docx / pdf (spec §11.3)",
)
def export_document(
    doc_id: str,
    format: str = "md",
    project: Project = Depends(get_accessible_project),
    db: Session = Depends(get_db),
) -> Response:
    doc = service.get_document(db, doc_id)
    if doc.project_id != project.id:
        raise HTTPException(status_code=404, detail="Document not found")
    payload, media_type = service.export_document(db, doc_id, format)
    ext = format if format in ("md", "docx", "pdf", "pptx") else "txt"
    # RFC 5987: ASCII fallback filename + UTF-8 filename* (Chinese titles safe)
    from urllib.parse import quote

    safe_ascii = "".join(
        ch for ch in doc.title if ch.isascii() and ch not in '"/\\<>:*?|'
    ).strip() or "document"
    filename_ascii = f"{safe_ascii.replace(' ', '_')}.{ext}"
    filename_utf8 = quote(f"{doc.title.replace(' ', '_')}.{ext}", safe="")
    return Response(
        content=payload,
        media_type=media_type,
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{filename_ascii}\"; "
                f"filename*=UTF-8''{filename_utf8}"
            )
        },
    )


@router.delete(
    "/{doc_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete document",
)
def delete_document(
    doc_id: str,
    project: Project = Depends(require_project_editor),
    db: Session = Depends(get_db),
) -> Response:
    service.delete_document(db, project.id, doc_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

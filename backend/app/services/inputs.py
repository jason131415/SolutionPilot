import io
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.customer_input import CustomerInput, INPUT_SOURCES
from app.schemas.customer_input import CustomerInputCreate, CustomerInputUpdate
from app.services.context_revision import lock_project_context, touch_project_context

# Sprint 32: sourced from settings so this service and the ASGI body-limit
# middleware enforce the same number instead of two drifting constants.
MAX_UPLOAD_BYTES = get_settings().max_upload_bytes


class UnsupportedFileTypeError(ValueError):
    def __init__(self, ext: str) -> None:
        self.ext = ext
        super().__init__(f"Unsupported file type: {ext}")


def list_inputs(db: Session, project_id: str) -> list[CustomerInput]:
    return list(
        db.scalars(
            select(CustomerInput)
            .where(CustomerInput.project_id == project_id)
            .order_by(CustomerInput.created_at.desc())
        ).all()
    )


def get_input(db: Session, project_id: str, input_id: str) -> CustomerInput:
    item = db.get(CustomerInput, input_id)
    if item is None or item.project_id != project_id:
        raise HTTPException(status_code=404, detail="Input not found")
    return item


def create_text_input(
    db: Session, project_id: str, payload: CustomerInputCreate
) -> CustomerInput:
    lock_project_context(db, project_id)
    item = CustomerInput(
        project_id=project_id,
        type="text",
        title=payload.title,
        content=payload.content,
        source=payload.source,
    )
    db.add(item)
    touch_project_context(db, project_id, "customer_input")
    db.commit()
    db.refresh(item)
    return item


def create_file_input(
    db: Session,
    project_id: str,
    file_name: str,
    data: bytes,
    source: str,
) -> CustomerInput:
    lock_project_context(db, project_id)
    if source not in INPUT_SOURCES:
        raise HTTPException(status_code=422, detail=f"Invalid source: {source}")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit",
        )

    try:
        input_type, content = _parse_document(file_name, data)
    except UnsupportedFileTypeError as exc:
        raise HTTPException(
            status_code=415, detail=f"Unsupported file type: {exc.ext}"
        ) from exc
    except HTTPException:
        # 解析器内部主动抛出的业务态（如 zip bomb 守卫的 413）必须原样透出，
        # 不得被下面的兜底改写成 422（Sprint 51 / WorkBuddy 独立验收发现 G）
        raise
    except Exception as exc:
        # A07: corrupted / unparseable uploads become a readable client error (4xx)
        raise HTTPException(
            status_code=422,
            detail="文件解析失败：文件可能已损坏或内容格式不受支持（支持 PDF/DOCX/TXT/MD）",
        ) from exc

    title = Path(file_name).stem[:200]
    item = CustomerInput(
        project_id=project_id,
        type=input_type,
        title=title,
        content=content,
        file_name=file_name,
        source=source,
    )
    db.add(item)
    touch_project_context(db, project_id, "customer_input")
    db.commit()
    db.refresh(item)
    return item


def _invalidate_bound_confirmations(db, source_id):
    from sqlalchemy import update
    from app.models.requirement import Requirement
    from uuid import uuid4
    from app.models.requirement_review import RequirementReviewEvent
    rows = db.scalars(select(Requirement).where(Requirement.source_id == source_id, Requirement.status == "confirmed")).all()
    if rows:
        db.add(RequirementReviewEvent(project_id=rows[0].project_id, request_id=str(uuid4()), actor_id="system",
            action="source_invalidated", details={"source_id": source_id,
                "changes": [{"id": r.id, "code": r.code, "before": "confirmed", "after": "proposed"} for r in rows],
                "succeeded": len(rows), "failed": 0}))
    db.execute(update(Requirement).where(Requirement.source_id == source_id, Requirement.status == "confirmed").values(status="proposed"))


def delete_input(db: Session, item: CustomerInput) -> None:
    project_id = item.project_id
    lock_project_context(db, project_id)
    _invalidate_bound_confirmations(db, item.id)
    db.delete(item)
    touch_project_context(db, project_id, "customer_input")
    db.commit()


def update_input(
    db: Session, project_id: str, input_id: str, payload: CustomerInputUpdate
) -> CustomerInput:
    lock_project_context(db, project_id)
    item = get_input(db, project_id, input_id)
    data = payload.model_dump(exclude_unset=True)
    if not data:
        return item
    if any(getattr(item, k) != v for k, v in data.items()):
        _invalidate_bound_confirmations(db, item.id)
    for key, value in data.items():
        setattr(item, key, value)
    touch_project_context(db, project_id, "customer_input")
    db.commit()
    db.refresh(item)
    return item


# Magic-number prefixes for the formats we hand to a third-party parser
# (Sprint 32). The filename extension is fully attacker-controlled, and a file
# merely *named* `.pdf` used to go straight into pypdf — which is exactly where
# the 41 advisories on pypdf 5.x live (crafted PDFs causing resource exhaustion).
#
# Text formats are deliberately absent: .txt/.md are only decoded, never fed to a
# parser, so a mismatched one yields garbled content rather than code execution.
# A NUL-byte check was considered and rejected — UTF-16 text is legitimately full
# of NUL bytes, and _decode_text supports it.
_MAGIC_PREFIXES: dict[str, tuple[bytes, ...]] = {
    ".pdf": (b"%PDF-",),
    ".docx": (b"PK\x03\x04",),  # OOXML is a zip container
}


def _parse_document(file_name: str, data: bytes) -> tuple[str, str]:
    """Extract text and the canonical type from an uploaded file."""
    ext = Path(file_name).suffix.lower()
    if ext == ".txt":
        return "txt", _decode_text(data)
    if ext in (".md", ".markdown"):
        return "markdown", _decode_text(data)
    if ext == ".pdf":
        _require_magic(ext, data)
        return "pdf", _extract_pdf(data)
    if ext == ".docx":
        _require_magic(ext, data)
        return "docx", _extract_docx(data)
    raise UnsupportedFileTypeError(ext)


def _require_magic(ext: str, data: bytes) -> None:
    """Reject a file whose content does not match its extension."""
    if not data.startswith(_MAGIC_PREFIXES[ext]):
        raise UnsupportedFileTypeError(ext)


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8", "utf-16", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _extract_pdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = [(page.extract_text() or "") for page in reader.pages]
    content = "\n\n".join(pages).strip()
    if not content:
        raise HTTPException(
            status_code=422,
            detail="PDF 未提取到有效文本，可能是图片扫描件。请先用可信 OCR 工具识别后上传可搜索 PDF，或将识别结果作为 TXT/Markdown 上传并保留原件核对。",
        )
    return content


# Sprint 50 (P1-14): zip-bomb guard for DOCX. The upload cap bounds the
# *compressed* size (≤20MB) — a high-ratio archive can decompress to ~1000x,
# and python-docx feeds the whole thing into lxml. Check the actual
# uncompressed size of the main XML part (and every entry) before parsing.
# Real documents carry a `word/document.xml` of tens of KB.
_MAX_DOCX_UNCOMPRESSED_BYTES = 20 * 1024 * 1024


def _guard_docx_decompressed_size(data: bytes) -> None:
    import zipfile

    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        total = 0
        for info in zf.infolist():
            total += info.file_size
            if total > _MAX_DOCX_UNCOMPRESSED_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=(
                        "文档解压后体积过大（解压守卫 "
                        f"{_MAX_DOCX_UNCOMPRESSED_BYTES // (1024 * 1024)}MB）"
                    ),
                )


def _extract_docx(data: bytes) -> str:
    import docx

    _guard_docx_decompressed_size(data)
    document = docx.Document(io.BytesIO(data))
    parts = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(parts).strip()

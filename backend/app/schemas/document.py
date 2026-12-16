from datetime import datetime

from pydantic import BaseModel, Field

from app.models.document import DOCUMENT_TYPES


class DocumentRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    project_id: str
    doc_type: str
    title: str
    content: str
    source_type: str
    source_hash: str | None = None
    verification_status: str = "pending"
    missing_facts: list = []
    missing_targets: list = []
    version: str = "1.0"
    confirmation: dict = {}
    created_at: datetime


class DocumentListRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    project_id: str
    doc_type: str
    title: str
    source_type: str
    source_hash: str | None = None
    verification_status: str = "pending"
    missing_facts: list = []
    missing_targets: list = []
    version: str = "1.0"
    stale: bool = False
    confirmation: dict = {}
    created_at: datetime


class DocumentGenerate(BaseModel):
    doc_type: str


class DocumentBatchGenerate(BaseModel):
    doc_types: list[str]


def validate_doc_type(doc_type: str) -> None:
    if doc_type not in DOCUMENT_TYPES:
        raise ValueError(f"Invalid document type: {doc_type}")


class DocumentEdit(BaseModel):
    content: str = Field(min_length=1, max_length=1000000)
    source_hash: str

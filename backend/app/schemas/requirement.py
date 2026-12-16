from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

RequirementCategory = Literal[
    "functional", "non_functional", "constraint", "business",
    "security", "integration", "compliance",
]
RequirementPriority = Literal["P0", "P1", "P2", "P3"]
RequirementStatus = Literal["proposed", "confirmed", "rejected"]


class RequirementCreate(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    description: str | None = None
    category: RequirementCategory = "functional"
    priority: RequirementPriority = "P1"
    source_id: str | None = None
    source_quote: str | None = None
    assumption: str | None = None


class RequirementUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    description: str | None = None
    category: RequirementCategory | None = None
    priority: RequirementPriority | None = None
    status: RequirementStatus | None = None
    source_id: str | None = None
    source_quote: str | None = None
    assumption: str | None = None


class RequirementRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    project_id: str
    code: str
    category: str
    title: str
    description: str | None
    priority: str
    source_type: str
    source_id: str | None
    source_quote: str | None
    confidence: float | None
    status: str
    assumption: str | None
    created_at: datetime
    updated_at: datetime


class RequirementBatchReview(BaseModel):
    group_reviewed: bool = False
    request_id: str = Field(min_length=1, max_length=64)
    requirement_ids: list[str] = Field(min_length=1, max_length=1000)
    action: Literal["confirm", "return", "clarify"]
    fingerprints: dict[str, str] = Field(default_factory=dict)

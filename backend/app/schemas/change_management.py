from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ChangeType = Literal[
    "requirement_modify",
    "requirement_add",
    "scope_change",
    "priority_change",
    "schedule_change",
    "other",
]
ChangeStatus = Literal["proposed", "approved", "rejected"]


class ChangeItem(BaseModel):
    field: str
    new_value: str | None = None


class ChangeCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    change_type: ChangeType = "other"
    description: str | None = None
    rationale: str | None = None
    requested_by: str | None = Field(default=None, max_length=100)
    target_requirement_id: str | None = None
    changes: list[ChangeItem] = Field(default_factory=list)


class ChangeRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    project_id: str
    code: str
    title: str
    change_type: str
    status: str
    description: str | None
    rationale: str | None
    requested_by: str | None
    target_requirement_id: str | None
    changes: list
    impact: dict | None
    created_at: datetime
    updated_at: datetime


class RequirementVersionRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    requirement_id: str
    version: int
    change_request_id: str | None
    code: str
    title: str
    category: str
    priority: str
    description: str | None
    status: str
    assumption: str | None
    created_at: datetime

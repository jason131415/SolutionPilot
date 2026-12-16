from datetime import datetime

from pydantic import BaseModel, Field


class PoCRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    project_id: str
    objective: str | None
    scope: list
    out_of_scope: list
    environment: str | None
    data: list
    users: list
    integrations: list
    status: str
    created_at: datetime
    updated_at: datetime


class PoCUpdate(BaseModel):
    objective: str | None = None
    scope: list | None = None
    out_of_scope: list | None = None
    environment: str | None = None
    data: list | None = None
    users: list | None = None
    integrations: list | None = None
    status: str | None = None


class TestCaseRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    poc_id: str
    project_id: str
    code: str
    scenario: str | None
    description: str | None
    metric: str | None
    target: str | None
    test_method: str | None
    related_requirement_ids: list[str]
    target_basis: str | None
    status: str
    created_at: datetime
    updated_at: datetime


class TestCaseCreate(BaseModel):
    scenario: str = Field(min_length=1)
    description: str | None = None
    metric: str | None = None
    target: str | None = None
    test_method: str | None = None
    related_requirement_ids: list[str] = Field(default_factory=list)


class TestCaseUpdate(BaseModel):
    scenario: str | None = Field(default=None, min_length=1)
    description: str | None = None
    metric: str | None = None
    target: str | None = None
    test_method: str | None = None
    related_requirement_ids: list[str] | None = None
    status: str | None = None


class PoCResponse(BaseModel):
    poc: PoCRead
    test_cases: list[TestCaseRead]


class PoCListResponse(BaseModel):
    poc: PoCRead | None
    test_cases: list[TestCaseRead]

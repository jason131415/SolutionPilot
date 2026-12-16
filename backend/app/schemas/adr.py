from datetime import datetime

from pydantic import BaseModel


class ADRRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    project_id: str
    code: str
    title: str
    context: str | None
    decision: str | None
    alternatives: list
    reason: str | None
    impact: list
    status: str
    related_component_ids: list
    created_at: datetime
    updated_at: datetime


class ADRUpdate(BaseModel):
    title: str | None = None
    context: str | None = None
    decision: str | None = None
    alternatives: list | None = None
    reason: str | None = None
    impact: list | None = None
    status: str | None = None
    related_component_ids: list | None = None


class TraceabilityNode(BaseModel):
    id: str
    code: str
    title: str
    status: str
    related: list[str]


class TraceabilityResponse(BaseModel):
    requirements: list[TraceabilityNode]
    components: list[TraceabilityNode]
    adrs: list[TraceabilityNode]
    poc_test_cases: list[TraceabilityNode]
    wbs: list[TraceabilityNode]
    # RC4-B1 P0-Q4: additive — requirement coverage dispositions and the P0/P1
    # gate. Optional so existing clients are unaffected.
    coverage: dict | None = None

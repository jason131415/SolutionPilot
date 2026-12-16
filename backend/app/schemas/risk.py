from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

RiskSeverity = Literal["critical", "high", "medium", "low"]
RiskStatus = Literal["open", "mitigated", "closed"]


class RiskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str | None = None
    category: str | None = None
    severity: RiskSeverity = "medium"
    status: RiskStatus = "open"


class RiskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = None
    category: str | None = None
    severity: RiskSeverity | None = None
    status: RiskStatus | None = None


class RiskRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    project_id: str
    title: str
    description: str | None
    category: str | None
    severity: str
    status: str
    created_at: datetime
    updated_at: datetime

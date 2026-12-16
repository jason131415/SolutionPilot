from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ClarificationPriority = Literal["critical", "high", "medium"]


class ClarificationCreate(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    why: str | None = None
    priority: ClarificationPriority = "high"


class ClarificationAnswer(BaseModel):
    answer: str = Field(min_length=1)


class ClarificationRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    project_id: str
    question: str
    answer: str | None
    why: str | None
    priority: str
    status: str
    created_at: datetime
    updated_at: datetime

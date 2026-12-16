from datetime import datetime

from pydantic import BaseModel, Field


class AIDesignRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    project_id: str
    capabilities: list
    # RC4-B1 P0-Q1: read-time projection of `capabilities` — "does this project
    # need AI at all?", with `rationale[0]` carrying the reason. No column, no
    # migration (see AIDesign.applicable).
    applicable: bool = True
    model_strategy: str | None
    rag_strategy: str | None
    agent_strategy: str | None
    tool_strategy: str | None
    evaluation_strategy: str | None
    safety_strategy: str | None
    rationale: list
    created_at: datetime
    updated_at: datetime


class AIDesignUpdate(BaseModel):
    capabilities: list | None = None
    model_strategy: str | None = None
    rag_strategy: str | None = None
    agent_strategy: str | None = None
    tool_strategy: str | None = None
    evaluation_strategy: str | None = None
    safety_strategy: str | None = None
    rationale: list | None = None


class AIDesignResponse(BaseModel):
    ai_design: AIDesignRead
    blueprint_ai_approach: str | None = Field(default=None, description="Source blueprint AI approach for cross-reference")


class AIDesignListResponse(BaseModel):
    ai_design: AIDesignRead | None

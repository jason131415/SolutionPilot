from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.source_anchor import SourceLinkedContent

BlueprintStatus = Literal["draft", "generated"]


class SolutionBlueprintRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    project_id: str
    business_goal: str | None
    design_principles: list
    solution_overview: str | None
    key_integrations: list
    security_approach: str | None
    deployment_approach: str | None
    ai_approach: str | None
    key_assumptions: list
    open_decisions: list
    human_edited: bool = False
    created_at: datetime
    updated_at: datetime


class RequirementDispositionEdit(SourceLinkedContent):
    disposition: Literal["non_component", "excluded", "not_applicable", "pending_confirmation"] = "non_component"


class SolutionBlueprintUpdate(BaseModel):
    requirement_dispositions: list[RequirementDispositionEdit] | None = None
    business_goal: str | None = None
    design_principles: list | None = None
    solution_overview: str | None = None
    key_integrations: list | None = None
    security_approach: str | None = None
    deployment_approach: str | None = None
    ai_approach: str | None = None
    key_assumptions: list | None = None
    open_decisions: list | None = None


ComponentType = Literal[
    "frontend", "backend", "ai", "data", "integration", "security",
    "infrastructure", "external_system", "org_delivery",
]
ComponentStatus = Literal["proposed", "confirmed"]


class ComponentCreate(BaseModel):
    capabilities: list[str] = Field(default_factory=list, max_length=100)
    purpose: str | None = None
    name: str = Field(min_length=1, max_length=120)
    type: ComponentType = "backend"
    description: str | None = None
    responsibility: str | None = None
    technology: str | None = None
    related_requirement_ids: list[str] = Field(default_factory=list)


class ComponentUpdate(BaseModel):
    capabilities: list[str] | None = Field(default=None, max_length=100)
    purpose: str | None = None
    name: str | None = Field(default=None, min_length=1, max_length=120)
    type: ComponentType | None = None
    description: str | None = None
    responsibility: str | None = None
    technology: str | None = None
    related_requirement_ids: list[str] | None = None
    status: ComponentStatus | None = None


class ComponentRead(BaseModel):
    capabilities: list = Field(default_factory=list)
    purpose: str | None = None
    model_config = {"from_attributes": True}

    id: str
    project_id: str
    name: str
    type: str
    description: str | None
    responsibility: str | None
    technology: str | None
    related_requirement_ids: list
    status: str
    created_at: datetime
    updated_at: datetime


class SolutionRead(BaseModel):
    blueprint: SolutionBlueprintRead | None
    components: list[ComponentRead]


class SolutionGenerateRequest(BaseModel):
    """Optional body for POST /solution/generate.

    rebuild=True: 全量重建 — delete all existing components (including
    human-edited ones) before inserting the freshly generated plan, instead
    of the default incremental merge (keep existing, add missing by name).
    """

    rebuild: bool = False


class SolutionGenerateRead(BaseModel):
    blueprint: SolutionBlueprintRead
    components: list[ComponentRead]
    created_components: list[ComponentRead]

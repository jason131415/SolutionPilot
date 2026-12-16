from datetime import datetime

from pydantic import BaseModel, Field


class TemplateCreate(BaseModel):
    """Create a template from a finished project (snapshot its solution knowledge)."""

    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    industry: str | None = Field(default=None, max_length=100)
    project_id: str


class TemplateRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    name: str
    # versioning: same group_key = same template family; version increments per re-save
    group_key: str
    version: int
    description: str | None
    industry: str | None
    source_project_id: str | None
    can_delete: bool = False
    snapshot: dict
    created_at: datetime
    updated_at: datetime


class TemplateInstantiate(BaseModel):
    """Instantiate a new project from a template."""

    name: str = Field(min_length=1, max_length=200)
    customer: str | None = Field(default=None, max_length=200)
    industry: str | None = Field(default=None, max_length=100)
    background: str | None = None
    goals: str | None = None


class TemplateDiffSection(BaseModel):
    """One section of the template-vs-project inheritance diff."""

    template_count: int
    project_count: int
    matched: int
    missing: list[str] = Field(default_factory=list)


class TemplateDiffBlueprint(BaseModel):
    """Blueprint / AI design section diff (fields with content in template)."""

    total: int
    inherited: int
    missing_sections: list[str] = Field(default_factory=list)


class TemplateDiffRead(BaseModel):
    """Diff between a template-instantiated project and its source template."""

    source_template_id: str
    template_name: str
    template_version: int
    completion: float  # 0..1 — share of template content still present in the project
    requirements: TemplateDiffSection
    components: TemplateDiffSection
    blueprint: TemplateDiffBlueprint
    ai_design: TemplateDiffBlueprint

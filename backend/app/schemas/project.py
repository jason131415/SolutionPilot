from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ProjectStage = Literal[
    "discovery",
    "requirements",
    "clarification",
    "solution",
    "review",
    "poc",
    "delivery",
]
ProjectStatus = Literal["active", "archived"]


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    customer: str | None = Field(default=None, max_length=200)
    industry: str | None = Field(default=None, max_length=100)
    background: str | None = None
    goals: str | None = None
    stage: ProjectStage = "discovery"


class ProjectUpdate(BaseModel):
    """Partial update — omitted fields keep their current value."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    customer: str | None = Field(default=None, max_length=200)
    industry: str | None = Field(default=None, max_length=100)
    background: str | None = None
    goals: str | None = None
    stage: ProjectStage | None = None
    status: ProjectStatus | None = None
    # Sprint 20-D2: delivery branding — accent color (hex) on exported deliverables
    brand_color: str | None = Field(default=None, pattern=r"^#?[0-9A-Fa-f]{6}$")


class ProjectRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    name: str
    customer: str | None
    industry: str | None
    background: str | None
    goals: str | None
    stage: str
    status: str
    source_template_id: str | None
    brand_color: str | None
    owner_id: str | None
    org_id: str | None
    created_at: datetime
    updated_at: datetime
    # Sprint 35A: effective role of the *caller* on this project, so the
    # frontend can render write buttons as disabled instead of letting the
    # user click and get a 403 (§5.15). One of superuser/org_admin/owner/
    # editor/viewer; None only for callers who should not have seen it.
    my_role: str | None = None


# ---- Sprint 22: project member management -----------------------------------


class ProjectMemberAdd(BaseModel):
    email: str = Field(max_length=255)
    role: Literal["owner", "editor", "viewer"] = "viewer"


class ProjectMemberUpdate(BaseModel):
    role: Literal["owner", "editor", "viewer"]


class ProjectMemberRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    project_id: str
    user_id: str
    role: str
    created_at: datetime

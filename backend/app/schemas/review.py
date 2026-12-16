from datetime import datetime

from pydantic import BaseModel, Field


class Finding(BaseModel):
    severity: str
    title: str
    description: str = ""
    recommendation: str = ""
    # RC4-B1 P0-Q5: a *blocking* finding gates downstream generation
    # (app.services.review_gate). Non-blocking findings keep the draft going
    # with a needs_review marker. Fields are optional and default to
    # non-blocking so every pre-existing review row stays valid.
    blocking: bool = False
    blocking_category: str | None = None
    related_requirement_codes: list[str] = Field(default_factory=list)


class ReviewRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    project_id: str
    overall_score: int
    scores: dict
    findings: list[Finding]
    status: str
    created_at: datetime


class ClarifyFindingRequest(BaseModel):
    finding_index: int = Field(ge=0)

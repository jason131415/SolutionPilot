"""Background job schemas (Sprint 38)."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class JobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    job_type: str
    status: str
    progress: int
    message: str
    error: str | None
    result: dict | None
    created_at: datetime | None
    updated_at: datetime | None


class JobCreated(BaseModel):
    job_id: str
    status: str

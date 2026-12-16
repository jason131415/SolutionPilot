from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

InputSource = Literal["customer", "meeting", "presales", "notes", "other"]


class CustomerInputCreate(BaseModel):
    """Free-text customer input (spec §4.3: 客户需求、会议纪要、售前记录、个人笔记)."""

    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1)
    source: InputSource = "customer"


class CustomerInputUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, min_length=1)
    source: InputSource | None = None


class CustomerInputRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    project_id: str
    type: str
    title: str
    content: str
    file_name: str | None
    source: str
    created_at: datetime
    updated_at: datetime

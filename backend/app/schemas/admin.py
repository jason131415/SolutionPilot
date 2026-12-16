"""Admin / organization-management schemas (Sprint 29).

User management is superuser-only; organization member management is open to
the organization's admins and platform superusers.
"""
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator

ORG_ROLES = {"admin", "member"}


class UserOrgBrief(BaseModel):
    id: str
    name: str
    role: str


class UserAdminRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    email: str
    display_name: str
    is_active: bool
    is_superuser: bool
    created_at: datetime
    organizations: list[UserOrgBrief] = []


class UserPatchRequest(BaseModel):
    """At least one field required; role/status changes are validated in the
    service (self-lockout and last-superuser protections)."""

    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    is_active: bool | None = None
    is_superuser: bool | None = None

    @field_validator("display_name")
    @classmethod
    def _strip_name(cls, v: str | None) -> str | None:
        if v is not None:
            v = v.strip()
            if not v:
                raise ValueError("display_name must not be empty")
        return v

    def has_fields(self) -> bool:
        return any(
            v is not None for v in (self.display_name, self.is_active, self.is_superuser)
        )


class UserPage(BaseModel):
    items: list[UserAdminRead]
    total: int
    page: int
    page_size: int


class OrgAdminRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    name: str
    created_at: datetime
    member_count: int = 0


class OrgPage(BaseModel):
    items: list[OrgAdminRead]
    total: int
    page: int
    page_size: int


class OrgMemberRead(BaseModel):
    model_config = {"from_attributes": True}

    user_id: str
    email: str
    display_name: str
    role: str
    joined_at: datetime


class OrgMemberAddRequest(BaseModel):
    email: EmailStr = Field(max_length=255)
    role: str = Field(default="member", pattern="^(admin|member)$")


class OrgMemberRolePatch(BaseModel):
    role: str = Field(pattern="^(admin|member)$")

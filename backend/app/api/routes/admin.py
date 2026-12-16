"""User & organization management endpoints (Sprint 29).

Access model (minimal closed loop):
  - User management (list/detail/patch): platform superuser only (403 otherwise).
  - Organization list: superuser only.
  - Organization member management: superuser OR that organization's admin
    (non-members get 404 so the org stays hidden; members lacking admin get 403).

These endpoints close the gap flagged as "optional, not done" in Sprint 23 —
administrators can now see users, add/remove organization members by registered
email, and adjust roles/status without a bootstrap script.
"""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_superuser
from app.core.database import get_db
from app.models.user import User
from app.schemas.admin import (
    OrgMemberAddRequest,
    OrgMemberRead,
    OrgMemberRolePatch,
    OrgPage,
    UserAdminRead,
    UserPage,
    UserPatchRequest,
)
from app.services import admin as service

router = APIRouter(prefix="/admin", tags=["admin"])

# ---- user management (superuser) --------------------------------------------


@router.get(
    "/users",
    response_model=UserPage,
    summary="List users (superuser only, paginated, search by email/name)",
)
def list_users(
    q: str = Query(default="", max_length=100, description="Search email or display name"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _user: User = Depends(require_superuser),
    db: Session = Depends(get_db),
) -> dict:
    rows, total = service.list_users(db, q=q, skip=(page - 1) * page_size, limit=page_size)
    return {
        "items": [service.to_user_admin_read(db, u) for u in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get(
    "/users/{user_id}",
    response_model=UserAdminRead,
    summary="User detail with organization memberships (superuser only)",
)
def get_user(
    user_id: str,
    _user: User = Depends(require_superuser),
    db: Session = Depends(get_db),
) -> UserAdminRead:
    target = service.get_user_or_404(db, user_id)
    return service.to_user_admin_read(db, target)


@router.patch(
    "/users/{user_id}",
    response_model=UserAdminRead,
    summary="Patch user (superuser only): name / active / superuser flags",
)
def patch_user(
    user_id: str,
    patch: UserPatchRequest,
    user: User = Depends(require_superuser),
    db: Session = Depends(get_db),
) -> UserAdminRead:
    if not patch.has_fields():
        raise HTTPException(status_code=422, detail="No fields to update")
    target = service.patch_user(db, user_id, patch, user)
    return service.to_user_admin_read(db, target)


# ---- organizations (superuser list; members managed by org admins) ----------


@router.get(
    "/organizations",
    response_model=OrgPage,
    summary="List organizations (superuser only, paginated)",
)
def list_organizations(
    q: str = Query(default="", max_length=100, description="Search org name"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _user: User = Depends(require_superuser),
    db: Session = Depends(get_db),
) -> dict:
    rows, total = service.list_orgs(db, q=q, skip=(page - 1) * page_size, limit=page_size)
    return {
        "items": [service.org_read(db, o) for o in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get(
    "/organizations/{org_id}/members",
    response_model=list[OrgMemberRead],
    summary="List organization members (org admin or superuser)",
)
def list_org_members(
    org_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[OrgMemberRead]:
    service.require_org_admin(db, user, org_id)
    return service.list_org_members(db, org_id)


@router.post(
    "/organizations/{org_id}/members",
    response_model=OrgMemberRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add member by registered email (org admin or superuser)",
)
def add_org_member(
    org_id: str,
    payload: OrgMemberAddRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrgMemberRead:
    org = service.require_org_admin(db, user, org_id)
    return service.add_org_member(db, org, payload)


@router.patch(
    "/organizations/{org_id}/members/{user_id}",
    response_model=OrgMemberRead,
    summary="Change member role (org admin or superuser; last admin protected)",
)
def set_org_member_role(
    org_id: str,
    user_id: str,
    payload: OrgMemberRolePatch,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrgMemberRead:
    org = service.require_org_admin(db, user, org_id)
    return service.set_org_member_role(db, org, user_id, payload.role)


@router.delete(
    "/organizations/{org_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove member (org admin or superuser; last admin protected)",
)
def remove_org_member(
    org_id: str,
    user_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    org = service.require_org_admin(db, user, org_id)
    service.remove_org_member(db, org, user_id)

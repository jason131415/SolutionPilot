"""Admin / organization-management service (Sprint 29).

Scope (minimal closed loop):
  - User management (superuser only): paginated list / detail / patch
    (display_name, is_active, is_superuser) with self-lockout and
    last-superuser protections.
  - Organization member management (org admin or superuser): list / add by
    registered email / role change / remove, with last-admin protection.

Existence of non-accessible resources stays hidden (404) per the project-wide
no-enumeration rule; capability failures that would leak nothing extra use 403
only when the caller is already authenticated.
"""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.organization import Organization
from app.models.organization_member import OrganizationMember
from app.models.user import User
from app.schemas.admin import (
    OrgAdminRead,
    OrgMemberAddRequest,
    OrgMemberRead,
    UserAdminRead,
    UserOrgBrief,
)
from app.services import auth as auth_service

# ---- user management (superuser) -------------------------------------------


def _user_orgs(db: Session, user_id: str) -> list[UserOrgBrief]:
    rows = db.execute(
        select(OrganizationMember, Organization.name)
        .join(Organization, Organization.id == OrganizationMember.org_id)
        .where(OrganizationMember.user_id == user_id)
        .order_by(OrganizationMember.created_at)
    ).all()
    return [
        UserOrgBrief(
            id=row.OrganizationMember.org_id,
            name=row.name,
            role=row.OrganizationMember.role,
        )
        for row in rows
    ]


def to_user_admin_read(db: Session, user: User) -> UserAdminRead:
    data = UserAdminRead.model_validate(user)
    data.organizations = _user_orgs(db, user.id)
    return data


def list_users(db: Session, q: str = "", skip: int = 0, limit: int = 50) -> tuple[list[User], int]:
    stmt = select(User)
    count_stmt = select(func.count(User.id))
    if q:
        needle = f"%{q.strip().lower()}%"
        cond = or_(User.email.ilike(needle), User.display_name.ilike(needle))
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    total = db.scalar(count_stmt) or 0
    rows = list(
        db.scalars(stmt.order_by(User.created_at.desc()).offset(skip).limit(limit)).all()
    )
    return rows, total


def get_user_or_404(db: Session, user_id: str) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return user


def _count_superusers(db: Session) -> int:
    return db.scalar(
        select(func.count(User.id)).where(User.is_superuser.is_(True))
    ) or 0


def patch_user(db: Session, target_id: str, patch, actor: User) -> User:
    """Patch a user's display_name / is_active / is_superuser with protections:

    - an actor cannot change their own account (prevents self-lockout and
      self-demotion from superuser);
    - the last remaining superuser cannot be demoted or deactivated
      (platform would lose its only administrator).
    """
    if target_id == actor.id:
        raise HTTPException(status_code=422, detail="You cannot modify your own account")
    target = get_user_or_404(db, target_id)
    changes = patch.model_dump(exclude_unset=True)

    if changes.get("is_superuser") is False or changes.get("is_active") is False:
        # Defensive depth-only branch: through the HTTP layer this is
        # unreachable — require_superuser guarantees actor.is_superuser, so
        # when target != actor and target is a superuser there are at least 2
        # superusers and `<= 1` never holds. It guards against internal misuse
        # of this service (e.g. a non-superuser actor patching the last admin).
        if target.is_superuser and _count_superusers(db) <= 1:
            raise HTTPException(
                status_code=422,
                detail="Cannot demote or deactivate the last platform superuser",
            )

    if "display_name" in changes:
        target.display_name = changes["display_name"]
    if "is_active" in changes:
        target.is_active = changes["is_active"]
        if not target.is_active:
            # keep refresh tokens revoked so reactivation starts from a clean
            # state; access tokens are already rejected by get_current_user.
            auth_service.revoke_all_user_refresh(db, target.id)
    if "is_superuser" in changes:
        target.is_superuser = changes["is_superuser"]
    db.commit()
    db.refresh(target)
    return target


# ---- organization management ------------------------------------------------


def list_orgs(db: Session, q: str = "", skip: int = 0, limit: int = 50) -> tuple[list[Organization], int]:
    stmt = select(Organization)
    count_stmt = select(func.count(Organization.id))
    if q:
        needle = f"%{q.strip()}%"
        stmt = stmt.where(Organization.name.ilike(needle))
        count_stmt = count_stmt.where(Organization.name.ilike(needle))
    total = db.scalar(count_stmt) or 0
    rows = list(
        db.scalars(stmt.order_by(Organization.created_at.desc()).offset(skip).limit(limit)).all()
    )
    return rows, total


def org_read(db: Session, org: Organization) -> OrgAdminRead:
    data = OrgAdminRead.model_validate(org)
    data.member_count = db.scalar(
        select(func.count(OrganizationMember.id)).where(OrganizationMember.org_id == org.id)
    ) or 0
    return data


def get_org_or_404(db: Session, org_id: str) -> Organization:
    org = db.get(Organization, org_id)
    if org is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    return org


def require_org_admin(db: Session, user: User, org_id: str) -> Organization:
    """Superuser, or a member with role=admin of this org. 404 keeps the org
    hidden from non-members; 403 only for authenticated members lacking admin."""
    org = get_org_or_404(db, org_id)
    if user.is_superuser:
        return org
    member = db.scalar(
        select(OrganizationMember).where(
            OrganizationMember.org_id == org_id,
            OrganizationMember.user_id == user.id,
        )
    )
    if member is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    if member.role != "admin":
        raise HTTPException(status_code=403, detail="Organization admin required")
    return org


def list_org_members(db: Session, org_id: str) -> list[OrgMemberRead]:
    rows = db.execute(
        select(OrganizationMember, User)
        .join(User, User.id == OrganizationMember.user_id)
        .where(OrganizationMember.org_id == org_id)
        .order_by(OrganizationMember.created_at)
    ).all()
    return [
        OrgMemberRead(
            user_id=row.User.id,
            email=row.User.email,
            display_name=row.User.display_name,
            role=row.OrganizationMember.role,
            joined_at=row.OrganizationMember.created_at,
        )
        for row in rows
    ]


def add_org_member(db: Session, org: Organization, payload: OrgMemberAddRequest) -> OrgMemberRead:
    email = payload.email.strip().lower()
    user = auth_service.get_user_by_email(db, email)
    if user is None:
        raise HTTPException(
            status_code=422,
            detail="No account found for this email - the user must register first",
        )
    existing = db.scalar(
        select(OrganizationMember).where(
            OrganizationMember.org_id == org.id,
            OrganizationMember.user_id == user.id,
        )
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail="User is already a member of this organization")
    member = OrganizationMember(org_id=org.id, user_id=user.id, role=payload.role)
    db.add(member)
    db.commit()
    db.refresh(member)
    return OrgMemberRead(
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
        role=member.role,
        joined_at=member.created_at,
    )


def _count_org_admins(db: Session, org_id: str) -> int:
    return db.scalar(
        select(func.count(OrganizationMember.id)).where(
            OrganizationMember.org_id == org_id,
            OrganizationMember.role == "admin",
        )
    ) or 0


def _member_or_404(db: Session, org_id: str, user_id: str) -> OrganizationMember:
    member = db.scalar(
        select(OrganizationMember).where(
            OrganizationMember.org_id == org_id,
            OrganizationMember.user_id == user_id,
        )
    )
    if member is None:
        raise HTTPException(status_code=404, detail="Organization member not found")
    return member


def set_org_member_role(db: Session, org: Organization, user_id: str, role: str) -> OrgMemberRead:
    member = _member_or_404(db, org.id, user_id)
    if role == member.role:
        pass  # no-op update
    elif member.role == "admin" and role != "admin" and _count_org_admins(db, org.id) <= 1:
        raise HTTPException(
            status_code=422,
            detail="Cannot demote the last admin of the organization",
        )
    member.role = role
    db.commit()
    db.refresh(member)
    user = db.get(User, user_id)
    return OrgMemberRead(
        user_id=user_id,
        email=user.email if user else "",
        display_name=user.display_name if user else "",
        role=member.role,
        joined_at=member.created_at,
    )


def remove_org_member(db: Session, org: Organization, user_id: str) -> None:
    member = _member_or_404(db, org.id, user_id)
    if member.role == "admin" and _count_org_admins(db, org.id) <= 1:
        raise HTTPException(
            status_code=422,
            detail="Cannot remove the last admin of the organization",
        )
    db.delete(member)
    db.commit()

"""Authentication & authorization dependencies.

Sprint 21: get_current_user / require_superuser.
Sprint 22: project-scoped access control.
Sprint 35A: pure role/visibility helpers moved to `services/authz.py` so
`services/` no longer imports `app.api.*` (§5.1). This module keeps only the
FastAPI Depends wrappers.
"""
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.organization import Organization
from app.models.organization_member import OrganizationMember
from app.models.project import Project
from app.models.user import User
from app.services import auth as auth_service
from app.services.authz import (
    EDITOR_ROLES,
    MANAGER_ROLES,
    can_access_project,
    get_project_role,
)

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    payload = auth_service.decode_token(credentials.credentials, "access")
    user = db.get(User, payload.get("sub"))
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="Invalid or inactive account")
    # Sprint 23 / P3-1: token_version is bumped on logout — any access token
    # issued before that moment must be rejected immediately.
    if payload.get("tv") != user.token_version:
        raise HTTPException(status_code=401, detail="Token invalidated by logout")
    return user


def require_superuser(user: User = Depends(get_current_user)) -> User:
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser required")
    return user


# ---------------------------------------------------------------------------
# Sprint 22 — project-scoped access (Depends wrappers over services.authz)
# ---------------------------------------------------------------------------


def get_accessible_project(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Project:
    """Resolve a project path param only when the caller may access it.

    Replaces `service.get_project(db, project_id)` inside project-scoped
    routes; on denial returns 404 so existence stays hidden.
    """
    project = db.get(Project, project_id)
    if project is None or not can_access_project(db, user, project):
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def require_project_editor(
    project: Project = Depends(get_accessible_project),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Project:
    """Project read access + write capability (viewer/outsider -> 403)."""
    role = get_project_role(db, user, project)
    if role not in EDITOR_ROLES:
        raise HTTPException(status_code=403, detail="Insufficient project permissions")
    return project


def require_project_manager(
    project: Project = Depends(get_accessible_project),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Project:
    """Project read access + management capability (member list / delete)."""
    role = get_project_role(db, user, project)
    if role not in MANAGER_ROLES:
        raise HTTPException(status_code=403, detail="Insufficient project permissions")
    return project


def get_user_primary_org(db: Session, user: User) -> Organization | None:
    """First organization the user belongs to (used to attribute new projects)."""
    org_id = db.scalar(
        select(OrganizationMember.org_id)
        .where(OrganizationMember.user_id == user.id)
        .order_by(OrganizationMember.created_at)
        .limit(1)
    )
    if org_id is None:
        return None
    return db.get(Organization, org_id)

"""Project-scoped authorization primitives (Sprint 35A).

Pure DB-level helpers — no FastAPI Depends, no HTTP. `api/deps.py` wraps these
in Depends; `services/*` may import them directly so the dependency direction
stays `api → services → models` (§5.1).

Access rules for a project (spec §6.3), any of these grants access:
  - platform superuser
  - project owner (projects.owner_id)
  - explicit project_members row (owner/editor/viewer)
  - organization admin whose org owns the project (organization_members.role=admin)

Denied callers are treated as 404 (not 403) at the route layer so project
existence is not leaked.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.organization_member import OrganizationMember
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.user import User

# Project-level roles, strongest first. Rank values are only for comparison
# when ordering matters; the role *strings* are what get_project_role returns
# and what the capability sets below hold.
PROJECT_ROLE_RANK = {"viewer": 0, "editor": 1, "owner": 2}
ORG_ADMIN_ROLE = "org_admin"
SUPERUSER_ROLE = "superuser"
# Roles that may manage a project's member list / delete the project.
MANAGER_ROLES = {"owner", ORG_ADMIN_ROLE, SUPERUSER_ROLE}
# Roles that may modify project content (everything except pure reads).
EDITOR_ROLES = {"editor", "owner", ORG_ADMIN_ROLE, SUPERUSER_ROLE}


def _member_role(db: Session, user_id: str, project_id: str) -> str | None:
    row = db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == user_id,
        )
    )
    return row.role if row is not None else None


def _org_admin_org_ids(db: Session, user_id: str) -> set[str]:
    return set(
        db.scalars(
            select(OrganizationMember.org_id).where(
                OrganizationMember.user_id == user_id,
                OrganizationMember.role == "admin",
            )
        ).all()
    )


def get_project_role(db: Session, user: User, project: Project) -> str | None:
    """Effective role of `user` on `project`.

    Returns one of "superuser" | "org_admin" | "owner" | "editor" | "viewer"
    or None when the user has no access.
    """
    if user.is_superuser:
        return SUPERUSER_ROLE
    if project.owner_id == user.id:
        return "owner"
    member_role = _member_role(db, user.id, project.id)
    if member_role is not None:
        return member_role
    if project.org_id in _org_admin_org_ids(db, user.id):
        return ORG_ADMIN_ROLE
    return None


def can_access_project(db: Session, user: User, project: Project) -> bool:
    return get_project_role(db, user, project) is not None


def visible_project_ids(db: Session, user: User) -> set[str]:
    """IDs of every project the user may see (spec §6.2 isolation)."""
    if user.is_superuser:
        return set(db.scalars(select(Project.id)).all())
    ids: set[str] = set()
    # own projects
    ids.update(
        db.scalars(select(Project.id).where(Project.owner_id == user.id)).all()
    )
    # explicit project membership
    ids.update(
        db.scalars(
            select(ProjectMember.project_id).where(ProjectMember.user_id == user.id)
        ).all()
    )
    # org-admin visibility: projects of orgs where the user is an org admin
    admin_org_ids = _org_admin_org_ids(db, user.id)
    if admin_org_ids:
        ids.update(
            db.scalars(
                select(Project.id).where(Project.org_id.in_(admin_org_ids))
            ).all()
        )
    return ids


def bulk_project_roles(db: Session, user: User, projects: list[Project]) -> dict[str, str | None]:
    """Effective role of `user` for every project in `projects`, in one pass.

    Avoids the N+1 that calling `get_project_role` per project would cause on
    the project list. Callers are expected to pass only projects the user may
    already see (so a None result means "should not have been listed").
    """
    if not projects:
        return {}
    if user.is_superuser:
        return {p.id: SUPERUSER_ROLE for p in projects}

    project_ids = [p.id for p in projects]
    owner_ids = {p.id for p in projects if p.owner_id == user.id}

    # one membership query for all listed projects
    member_rows = db.execute(
        select(ProjectMember.project_id, ProjectMember.role).where(
            ProjectMember.user_id == user.id,
            ProjectMember.project_id.in_(project_ids),
        )
    ).all()
    member_map: dict[str, str] = {pid: role for pid, role in member_rows}

    admin_org_ids = _org_admin_org_ids(db, user.id)
    org_admin_ids = {
        p.id for p in projects if p.org_id is not None and p.org_id in admin_org_ids
    }

    result: dict[str, str | None] = {}
    for p in projects:
        if p.id in owner_ids:
            result[p.id] = "owner"
        elif p.id in member_map:
            result[p.id] = member_map[p.id]
        elif p.id in org_admin_ids:
            result[p.id] = ORG_ADMIN_ROLE
        else:
            result[p.id] = None
    return result

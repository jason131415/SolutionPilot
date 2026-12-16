from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.services.authz import visible_project_ids
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.user import User
from app.schemas.project import ProjectCreate, ProjectUpdate
from app.services.context_revision import touch_project_context

PROJECT_MEMBER_ROLES = ("owner", "editor", "viewer")


def list_projects(db: Session, user: User) -> list[Project]:
    """Projects the user may see, most recently updated first (spec §6.2)."""
    ids = visible_project_ids(db, user)
    if not ids:
        return []
    return list(
        db.scalars(
            select(Project).where(Project.id.in_(ids)).order_by(Project.updated_at.desc())
        ).all()
    )


def get_project(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def create_project(db: Session, user: User, payload: ProjectCreate) -> Project:
    data = payload.model_dump()
    data["owner_id"] = user.id
    data["org_id"] = _primary_org_id(db, user)
    project = Project(**data)
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


def _primary_org_id(db: Session, user: User) -> str | None:
    """First org the user belongs to; None if the user has no org yet."""
    from app.models.organization_member import OrganizationMember

    return db.scalar(
        select(OrganizationMember.org_id)
        .where(OrganizationMember.user_id == user.id)
        .order_by(OrganizationMember.created_at)
        .limit(1)
    )


def update_project(db: Session, project: Project, payload: ProjectUpdate) -> Project:
    data = payload.model_dump(exclude_unset=True)
    context_fields = {"customer", "industry", "background", "goals"}
    for key, value in data.items():
        setattr(project, key, value)
    if context_fields.intersection(data):
        touch_project_context(db, project.id, "project_context")
    db.commit()
    db.refresh(project)
    return project


def delete_project(db: Session, project: Project) -> None:
    db.delete(project)
    db.commit()


# ---------------------------------------------------------------------------
# project member management (owner / org admin / superuser only — enforced by
# require_project_manager at the route layer)
# ---------------------------------------------------------------------------


def list_members(db: Session, project: Project) -> list[ProjectMember]:
    return list(
        db.scalars(
            select(ProjectMember)
            .where(ProjectMember.project_id == project.id)
            .order_by(ProjectMember.created_at)
        ).all()
    )


def add_member(db: Session, project: Project, email: str, role: str) -> ProjectMember:
    role = role.lower()
    if role not in PROJECT_MEMBER_ROLES:
        raise HTTPException(status_code=422, detail=f"Invalid role: {role}")
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    existing = db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project.id,
            ProjectMember.user_id == user.id,
        )
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail="User is already a member")
    if role == "owner" and project.owner_id != user.id:
        # keep projects.owner_id authoritative; a promoted "owner" member is
        # downgraded to editor so ownership stays unambiguous
        role = "editor"
    member = ProjectMember(project_id=project.id, user_id=user.id, role=role)
    db.add(member)
    db.commit()
    db.refresh(member)
    return member


def update_member_role(
    db: Session, project: Project, user_id: str, role: str
) -> ProjectMember:
    role = role.lower()
    if role not in PROJECT_MEMBER_ROLES:
        raise HTTPException(status_code=422, detail=f"Invalid role: {role}")
    member = db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project.id,
            ProjectMember.user_id == user_id,
        )
    )
    if member is None:
        raise HTTPException(status_code=404, detail="Member not found")
    if member.role == "owner" and project.owner_id == user_id:
        raise HTTPException(status_code=400, detail="Cannot change the project owner's role")
    if role == "owner":
        # workbuddy P3-1: keep both write paths consistent — membership can
        # never grant "owner"; projects.owner_id is the single source of truth
        # (POST /members already downgrades, PATCH now behaves identically)
        role = "editor"
    member.role = role
    db.commit()
    db.refresh(member)
    return member


def remove_member(db: Session, project: Project, user_id: str) -> None:
    if project.owner_id == user_id:
        raise HTTPException(status_code=400, detail="Cannot remove the project owner")
    member = db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project.id,
            ProjectMember.user_id == user_id,
        )
    )
    if member is None:
        raise HTTPException(status_code=404, detail="Member not found")
    db.delete(member)
    db.commit()

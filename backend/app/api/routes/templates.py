from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.api.deps import (
    EDITOR_ROLES,
    can_access_project,
    get_accessible_project,
    get_current_user,
    get_project_role,
)
from app.core.database import get_db
from app.models.project import Project
from app.models.project_template import ProjectTemplate
from app.models.user import User
from app.schemas.project import ProjectRead
from app.schemas.project_template import TemplateCreate, TemplateInstantiate, TemplateRead
from app.services import templates as service

router = APIRouter(prefix="/templates", tags=["templates"])


def _template_source_project(
    payload: TemplateCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Project:
    """Source project must be visible AND editable (editor+) to be snapshotted."""
    project = get_accessible_project(payload.project_id, user, db)
    if get_project_role(db, user, project) not in EDITOR_ROLES:
        raise HTTPException(status_code=403, detail="Insufficient project permissions")
    return project


def _get_accessible_template(
    template_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectTemplate:
    """Resolve a template only when the caller may access it (P1-1 fix:
    list/get/instantiate now honour template ownership like projects; on
    denial return 404 so template existence stays hidden)."""
    tpl = service.get_template(db, template_id)
    if not service.can_access_template(db, user, tpl):
        raise HTTPException(status_code=404, detail="Template not found")
    return tpl


def _template_delete_auth(
    template_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectTemplate:
    """Superusers, the template creator, or owners of the source project may
    delete."""
    tpl = service.get_template(db, template_id)
    if service.template_delete_permissions(db, user, [tpl])[tpl.id]:
        return tpl
    raise HTTPException(status_code=403, detail="Only the template creator or source project owner may delete this template")


def _template_reads(templates: list[ProjectTemplate], user: User, db: Session) -> list[TemplateRead]:
    permissions = service.template_delete_permissions(db, user, templates)
    return [TemplateRead.model_validate(t).model_copy(update={"can_delete": permissions[t.id]}) for t in templates]


def _hide_source_project_id(
    tpl: ProjectTemplate, user: User, db: Session
) -> dict:
    """P1-1: never leak the source project id to callers who could not access
    that project directly (only superuser / template creator / source-project
    viewers keep it)."""
    reveal = user.is_superuser or tpl.owner_id == user.id
    if not reveal and tpl.source_project_id:
        project = db.get(Project, tpl.source_project_id)
        reveal = project is not None and can_access_project(db, user, project)
    data = _template_reads([tpl], user, db)[0].model_dump()
    if not reveal:
        data["source_project_id"] = None
    return data


@router.get("", response_model=list[TemplateRead], summary="List project templates")
def list_templates(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TemplateRead]:
    return _template_reads(service.visible_templates(db, user), user, db)


@router.post(
    "",
    response_model=TemplateRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create template from a project (snapshot solution knowledge)",
)
def create_template(
    payload: TemplateCreate,
    _source: Project = Depends(_template_source_project),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TemplateRead:
    template = service.create_template(
        db,
        project_id=payload.project_id,
        name=payload.name,
        description=payload.description,
        industry=payload.industry,
        user=user,
    )
    return _template_reads([template], user, db)[0]


@router.get("/{template_id}", response_model=TemplateRead, summary="Get template")
def get_template(
    tpl: ProjectTemplate = Depends(_get_accessible_template),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return _hide_source_project_id(tpl, user, db)


@router.get(
    "/{template_id}/versions",
    response_model=list[TemplateRead],
    summary="List all versions of the same template family (newest first)",
)
def list_template_versions(
    template_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TemplateRead]:
    # only versions whose family root the caller may access are returned
    family = service.list_template_versions(db, template_id)
    visible = [t for t in family if service.can_access_template(db, user, t)]
    return _template_reads(visible, user, db)


@router.post(
    "/{template_id}/instantiate",
    response_model=ProjectRead,
    status_code=status.HTTP_201_CREATED,
    summary="Instantiate a new project from a template",
)
def instantiate_project(
    payload: TemplateInstantiate,
    _tpl: ProjectTemplate = Depends(_get_accessible_template),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Project:
    return service.instantiate_project(db, _tpl.id, payload, user)


@router.delete(
    "/{template_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete template",
)
def delete_template(
    _tpl: ProjectTemplate = Depends(_template_delete_auth),
    db: Session = Depends(get_db),
) -> Response:
    service.delete_template(db, _tpl)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

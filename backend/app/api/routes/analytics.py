from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.services.authz import visible_project_ids
from app.core.database import get_db
from app.models.user import User
from app.schemas.llm_usage import LLMUsageRead
from app.services import llm_usage as service

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get(
    "/llm-usage",
    response_model=LLMUsageRead,
    summary="Aggregate LLM usage across visible projects (spec §12.1)",
)
def global_llm_usage(
    days: int = Query(30, ge=1, le=365),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> LLMUsageRead:
    return LLMUsageRead(
        **service.usage_summary(
            db, project_ids=visible_project_ids(db, user), days=days
        )
    )

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.services import dashboard as service

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/overview", summary="Dashboard overview with real metrics (spec §4.1)")
def overview(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    # Sprint 50 (P0-6): aggregation moved to services/dashboard.py — the route
    # is a thin Depends + call, per §2/§5.8.
    return service.overview(db, user)

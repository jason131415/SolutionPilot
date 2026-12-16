import logging

from fastapi import APIRouter, Depends, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.schemas.health import (
    DatabaseStatus,
    HealthResponse,
    LivenessResponse,
    ReadinessResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Legacy health (liveness + DB readiness, RC1 compatibility)",
)
def health(db: Session = Depends(get_db)) -> HealthResponse:
    """Report API status and PostgreSQL connectivity (SELECT 1 probe).

    RC1 P0-05: the full exception is logged server-side but NEVER returned to
    the client — this endpoint is public, and a raw driver error would leak
    hostnames, ports, connection URLs, usernames and internal topology.

    RC3-03: kept for compatibility with RC1 scripts and the frontend health
    badge. New deployments should use /health/live and /health/ready.
    """
    settings = get_settings()
    db_status = "up"
    try:
        db.execute(text("SELECT 1"))
    except Exception:  # pragma: no cover - exercised only when DB is unreachable
        db_status = "down"
        logger.exception("[health] database connectivity probe failed")

    return HealthResponse(
        status="ok" if db_status == "up" else "degraded",
        database=DatabaseStatus(status=db_status),
        version=settings.app_version,
    )


@router.get(
    "/health/live",
    response_model=LivenessResponse,
    summary="Liveness — is the FastAPI process alive?",
)
def liveness() -> LivenessResponse:
    """Process liveness. Never touches the database, so it stays 200 while
    PostgreSQL is down. Docker's backend healthcheck uses this endpoint so a
    transient DB failure does not make Docker restart the backend container
    (RC3-03)."""
    settings = get_settings()
    return LivenessResponse(status="ok", version=settings.app_version)


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessResponse, "description": "Not ready"}},
    summary="Readiness — can this instance serve business traffic?",
)
def readiness(response: Response, db: Session = Depends(get_db)) -> ReadinessResponse:
    """Readiness: at minimum PostgreSQL must answer SELECT 1.

    200 = ready to serve. 503 = not ready (e.g. database unreachable). The
    response never leaks the database hostname, connection string, username or
    driver exception — the full exception goes only to the server-side log
    (RC1 P0-05)."""
    settings = get_settings()
    try:
        db.execute(text("SELECT 1"))
    except Exception:  # pragma: no cover - exercised only when DB is unreachable
        logger.exception("[health] readiness probe failed (database unreachable)")
        response.status_code = 503
        return ReadinessResponse(
            status="unavailable",
            database=DatabaseStatus(status="down"),
            version=settings.app_version,
        )

    return ReadinessResponse(
        status="ok",
        database=DatabaseStatus(status="up"),
        version=settings.app_version,
    )

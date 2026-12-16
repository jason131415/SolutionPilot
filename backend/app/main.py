import logging

# Sprint 27 workbuddy P3-5: ensure app-level loggers (gate transitions,
# notification outcomes, ...) are visible in container logs, not just stderr.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

# Sprint 31: was print() — §5.4 bans print outright, and these two lines were
# the last ones in app/ other than the registered Sprint 32 item in auth.py.
logger = logging.getLogger(__name__)

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI

from app.api.routes import (
    adrs,
    admin,
    agent_runs,
    ai_design,
    analytics,
    architecture,
    auth,
    change_management,
    clarifications,
    consistency,
    dashboard,
    data_readiness,
    delivery,
    documents,
    health,
    inputs,
    jobs,    poc,
    projects,
    requirements,
    reviews,
    risks,
    solution,
    templates,
    workflow,
)
from app.api.deps import get_current_user
from app.core.body_limit import BodySizeLimitMiddleware
from app.core.config import get_settings, validate_production_settings
from app.core.database import SessionLocal
from app.core.monitoring import init_sentry
from app.core.observability import RequestContextMiddleware, configure_logging
from app.services import auth as auth_service
from app.services import jobs as jobs_service
from app.services import templates as template_service

settings = get_settings()

# RC3-02: attach the request_id filter to the root logger (so every existing
# logger.info(...) becomes request-correlated) and switch to JSON log lines
# when LOG_JSON=true (production). Must run before any request is served.
configure_logging(json_logs=settings.log_json)

# RC1 P0-04: fail fast on production misconfiguration at boot (missing
# SECRET_KEY / LLM_API_KEY raise; missing SMTP_HOST logs a warning). In
# development this is a no-op. Must run before the app serves any request.
for _problem in validate_production_settings(settings):
    logger.warning("[config] %s", _problem)

# RC3-04: optional Sentry error aggregation. No DSN / APP_ENV=test => no-op;
# never blocks startup, never sends PII (see app/core/monitoring.py).
init_sentry(settings)

# Sprint 21: every business router is gated by authentication (401 without a
# valid access token). /auth/*, /health, /docs stay public. Project-scoped
# authorization (404/403 + data isolation) arrives in Sprint 22.
_AUTH_DEP = [Depends(get_current_user)]


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Sprint 21: seed the bootstrap superuser + backfill legacy project
    ownership on startup (idempotent, no-op when already seeded).
    Sprint 22 fix (workbuddy P1-1): also backfill template ownership."""
    try:
        db = SessionLocal()
        try:
            admin, created = auth_service.bootstrap_admin(db)
            backfilled = auth_service.backfill_project_ownership(db)
            tpl_backfilled = template_service.backfill_template_ownership(db)
            if admin is not None:
                # D9 (Sprint 28 workbuddy P3): distinguish a fresh provisioning
                # from a pre-existing admin — the log must not claim it created
                # an account that was already there.
                verb = "created" if created else "verified existing"
                logger.info(
                    "[bootstrap] %s superuser %s + default org "
                    "(backfilled %s legacy projects, %s templates)",
                    verb,
                    admin.email,
                    backfilled,
                    tpl_backfilled,
                )
        finally:
            db.close()
    except Exception:  # never block startup on seeding
        logger.exception("[bootstrap] skipped")
    # Sprint 38: a crash may leave jobs in `running` — flip them to `interrupted`
    # so the frontend never waits on a zombie job.
    try:
        stale = jobs_service.interrupt_stale_jobs()
        if stale:
            logger.warning("[jobs] marked %s stale job(s) as interrupted", stale)
    except Exception:  # never block startup on job housekeeping
        logger.exception("[jobs] stale-job sweep failed")
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="SolutionPilot - AI Solution Engineering Workspace backend",
    lifespan=lifespan,
)

# Sprint 30 阶段 1.2: CORS middleware removed. The browser talks to the backend
# ONLY same-origin through the Next.js /api/* rewrite (directRequest was deleted),
# so there is no cross-origin browser request left to authorize — the allowlist
# here had become dead config coupled to the old hardcoded-127.0.0.1 bug.

# Sprint 32: cap the request body *before* Starlette parses it. Starlette's
# MultiPartParser caps form-field size but not file parts — those spool straight
# to disk, so a route-level check runs too late to prevent the fill.
app.add_middleware(
    BodySizeLimitMiddleware, max_bytes=settings.max_request_body_bytes
)
# RC3-01/02: request correlation + structured access logging. Added last so it
# wraps the whole stack (outermost): X-Request-ID is assigned before body-size
# checks and every request - including a 413 from BodySizeLimitMiddleware -
# gets an access-log line. Pure ASGI, no SSE buffering.
app.add_middleware(RequestContextMiddleware)

app.include_router(health.router, prefix=settings.api_v1_prefix)
app.include_router(auth.router, prefix=settings.api_v1_prefix)
app.include_router(admin.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(projects.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(inputs.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(requirements.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(clarifications.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(consistency.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(risks.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(dashboard.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(data_readiness.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(solution.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(ai_design.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(reviews.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(workflow.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(poc.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(delivery.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(documents.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(agent_runs.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(adrs.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(analytics.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(templates.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(change_management.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(architecture.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)
app.include_router(jobs.router, prefix=settings.api_v1_prefix, dependencies=_AUTH_DEP)


@app.get("/", tags=["root"])
def root() -> dict:
    return {
        "service": settings.app_name,
        "version": settings.app_version,
        "docs": "/docs",
        "health": f"{settings.api_v1_prefix}/health",
        "health_live": f"{settings.api_v1_prefix}/health/live",
        "health_ready": f"{settings.api_v1_prefix}/health/ready",
    }


from pydantic import BaseModel


class DatabaseStatus(BaseModel):
    status: str
    # RC1 P0-05: the `error` field was removed on purpose — the raw driver
    # exception used to be echoed here, leaking connection details from a
    # public endpoint. Server-side logs keep the full detail.


class HealthResponse(BaseModel):
    """Legacy /health response (RC1 compatibility, kept for existing scripts)."""

    status: str
    database: DatabaseStatus
    version: str


class LivenessResponse(BaseModel):
    """GET /api/v1/health/live — "is the FastAPI process alive?".

    Never touches the database, so it answers 200 even when PostgreSQL is
    down. Docker uses this as the backend container healthcheck so a transient
    DB blip does not restart the container.
    """

    status: str
    version: str


class ReadinessResponse(BaseModel):
    """GET /api/v1/health/ready — "can this instance serve business traffic?".

    Probes PostgreSQL (SELECT 1). 200 when ready, 503 when not. The body never
    contains the database hostname, connection string, username or driver
    exception — full detail goes to the server-side log only (RC1 P0-05).
    """

    status: str
    database: DatabaseStatus
    version: str

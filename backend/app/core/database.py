from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings

settings = get_settings()

# Sprint 33: pool sizing is explicit. Previously it defaulted to 5 + 10
# overflow = 15 connections while anyio runs sync endpoints on 40 threads, so
# concurrent requests queued on the pool instead of running. See Settings for
# the arithmetic and the multi-worker caveat.
engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    pool_timeout=settings.db_pool_timeout_seconds,
    # Sprint 50: otherwise a connection to a silently-dropped address
    # (Windows `localhost` → ::1 against an IPv4-only publish) hangs forever.
    connect_args={"connect_timeout": settings.db_connect_timeout_seconds},
)
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


class Base(DeclarativeBase):
    """Declarative base for all ORM models (added from Sprint 1 onward)."""


def get_db():
    """FastAPI dependency that yields a database session."""
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()

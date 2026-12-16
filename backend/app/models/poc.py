import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

POC_STATUSES = ["proposed", "confirmed"]
TEST_CASE_STATUSES = ["pending", "executed", "passed", "failed"]


def _uuid() -> str:
    return str(uuid.uuid4())


class PoC(Base):
    """PoC design — one per project (spec §11.1)."""

    __tablename__ = "pocs"
    __table_args__ = (UniqueConstraint("project_id", name="uq_pocs_project"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    objective: Mapped[str | None] = mapped_column(Text, nullable=True)
    scope: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    out_of_scope: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    environment: Mapped[str | None] = mapped_column(Text, nullable=True)
    data: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    users: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    integrations: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="proposed")
    freshness_epoch: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class PoCTestCase(Base):
    """PoC test case — acceptance criteria must be verifiable metrics (spec §11.1)."""

    __tablename__ = "poc_test_cases"
    # Sprint 48 (P0-3): codes are numbered per PoC (`_next_tc_number`); the
    # constraint turns a numbering race into a 409 instead of silent duplicates.
    __table_args__ = (
        UniqueConstraint("poc_id", "code", name="uq_poc_test_cases_poc_code"),
        UniqueConstraint("poc_id", "generated_key", name="uq_poc_test_cases_generated_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    poc_id: Mapped[str] = mapped_column(
        ForeignKey("pocs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    code: Mapped[str] = mapped_column(String(16), nullable=False)
    scenario: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    metric: Mapped[str | None] = mapped_column(String(120), nullable=True)
    target: Mapped[str | None] = mapped_column(String(120), nullable=True)
    test_method: Mapped[str | None] = mapped_column(String(200), nullable=True)
    related_requirement_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    target_basis: Mapped[str | None] = mapped_column(String(32), nullable=True)
    generated_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

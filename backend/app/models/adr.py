from datetime import datetime
from uuid import uuid4

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

ADR_STATUSES = ["proposed", "accepted", "superseded"]


def _uuid() -> str:
    return str(uuid4())


class ArchitectureDecision(Base):
    """Architecture Decision Record (spec §13.1)."""

    __tablename__ = "adrs"

    # Sprint 30 阶段 1.4: same batch-numbering defect as requirements.code, but
    # `adrs.generate_adrs` was still live-broken — one project held 7 ADRs all
    # numbered ADR-001, each with a different title. Generator fixed; constraint
    # is the backstop.
    __table_args__ = (
        UniqueConstraint("project_id", "code", name="uq_adrs_project_code"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    code: Mapped[str] = mapped_column(String(16), index=True)
    title: Mapped[str] = mapped_column(String(200))
    context: Mapped[str | None] = mapped_column(Text)
    decision: Mapped[str | None] = mapped_column(Text)
    alternatives: Mapped[list] = mapped_column(JSON, default=list)
    reason: Mapped[str | None] = mapped_column(Text)
    impact: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(16), default="proposed")
    related_component_ids: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

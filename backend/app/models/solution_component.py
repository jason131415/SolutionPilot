import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

# spec §7.1 suggested types
# B2-R4 / F-P0-3: `org_delivery` carries organisation, staffing and delivery
# commitments (team size, PM qualification, 等保整改, delivery promises). Without
# it those requirements had no component they could legitimately attach to, so
# they were silently dropped even when their full text reached the model.
COMPONENT_TYPES = [
    "frontend",
    "backend",
    "ai",
    "data",
    "integration",
    "security",
    "infrastructure",
    "external_system",
    "org_delivery",
]
COMPONENT_STATUSES = ["proposed", "confirmed"]


def _uuid() -> str:
    return str(uuid.uuid4())


class SolutionComponent(Base):
    """Solution component with requirement traceability (spec §7.1 / §9)."""

    __tablename__ = "solution_components"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False, default="backend")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    responsibility: Mapped[str | None] = mapped_column(Text, nullable=True)
    technology: Mapped[str | None] = mapped_column(String(200), nullable=True)
    capabilities: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    purpose: Mapped[str | None] = mapped_column(Text, nullable=True)
    related_requirement_ids: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="proposed")
    # B2-R4 / D-02: component-level provenance. NULL for historical rows and for
    # components written outside a generation (manual edits keep it NULL rather
    # than claiming attribution they do not have).
    generation_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True, index=True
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

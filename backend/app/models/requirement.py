import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

REQUIREMENT_CATEGORIES = [
    "functional", "non_functional", "constraint", "business",
    "security", "integration", "compliance",
]
REQUIREMENT_PRIORITIES = ["P0", "P1", "P2", "P3"]
REQUIREMENT_STATUSES = ["proposed", "confirmed", "rejected"]
REQUIREMENT_SOURCE_TYPES = ["customer_input", "manual", "template"]


def _uuid() -> str:
    return str(uuid.uuid4())


class Requirement(Base):
    """Structured requirement object (spec §5.1)."""

    __tablename__ = "requirements"

    # Sprint 30 阶段 1.4: `code` is a business key. It used to be generated with
    # `SELECT max(code) + 1` inside an insert loop, and because max() cannot see
    # unflushed rows every row in a batch got the same code — live data held 11
    # requirements numbered RQ-010. The generator is fixed; this constraint is
    # the backstop so the class of bug cannot silently recur.
    __table_args__ = (
        UniqueConstraint("project_id", "code", name="uq_requirements_project_code"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    code: Mapped[str] = mapped_column(String(16), nullable=False)
    category: Mapped[str] = mapped_column(String(24), nullable=False, default="functional")
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    priority: Mapped[str] = mapped_column(String(4), nullable=False, default="P1")
    source_type: Mapped[str] = mapped_column(
        String(24), nullable=False, default="manual"
    )
    source_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    source_quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="proposed")
    assumption: Mapped[str | None] = mapped_column(Text, nullable=True)
    # RC4 consistency: project context clock value this row was extracted or
    # last edited at. A row whose epoch trails the customer-input revision is
    # unverified evidence — this is what makes a *deleted* input detectable
    # (the row is gone, so no timestamp comparison could ever notice).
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

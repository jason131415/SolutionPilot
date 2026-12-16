import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

RISK_SEVERITIES = ["critical", "high", "medium", "low"]
RISK_STATUSES = ["open", "mitigated", "closed"]


def _uuid() -> str:
    return str(uuid.uuid4())


class Risk(Base):
    """Risk register item (spec table 11 Risk 风险登记)."""

    __tablename__ = "risks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str | None] = mapped_column(String(32), nullable=True)
    severity: Mapped[str] = mapped_column(
        String(16), nullable=False, default="medium"
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    # RC4 consistency: project context clock value this risk was registered or
    # last edited at (see Requirement.freshness_epoch).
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

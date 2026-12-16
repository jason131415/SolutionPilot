"""Project release-gate notification state (Sprint 27, D1).

Tracks the last observed release-gate status per project so that an IM
notification is sent exactly once per 阻断 <-> 通过 transition.
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, Boolean, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ProjectGateState(Base):
    __tablename__ = "project_gate_states"

    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    gate_passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

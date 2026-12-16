import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

CHANGE_TYPES = [
    "requirement_modify",
    "requirement_add",
    "scope_change",
    "priority_change",
    "schedule_change",
    "other",
]
CHANGE_STATUSES = ["proposed", "approved", "rejected"]

# fields that may be changed through a change request (approved → applied)
CHANGEABLE_FIELDS = [
    "title",
    "description",
    "priority",
    "category",
    "status",
    "assumption",
]


def _uuid() -> str:
    return str(uuid.uuid4())


class ChangeRequest(Base):
    """Requested change to a confirmed requirement (Sprint 18 feature B).

    A change request targets a requirement (or adds a new one) and lists the
    field-level changes. Approval applies the changes to the requirement,
    snapshots a RequirementVersion for audit, and marks affected documents
    stale so they are re-generated.
    """

    __tablename__ = "change_requests"
    # Sprint 48 (P0-3): backstop for the read-then-write code sequence — a
    # concurrent create computing the same CR-NNN must violate the constraint
    # (→ 409) instead of silently duplicating.
    __table_args__ = (
        UniqueConstraint("project_id", "code", name="uq_change_requests_project_code"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    code: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    change_type: Mapped[str] = mapped_column(String(32), nullable=False, default="other")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="proposed", index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # optional target requirement for requirement_modify / priority_change / …
    target_requirement_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # [{"field": "priority", "old_value": "P1", "new_value": "P0"}]
    changes: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # computed impact snapshot: {components, reviews, stale_documents, summary}
    impact: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


class RequirementVersion(Base):
    """Immutable version snapshot of a requirement, taken on approved change
    requests (Sprint 18 feature B). Full field copy — no FK reads needed to
    reconstruct history."""

    __tablename__ = "requirement_versions"
    # Sprint 48 (P0-3): two CRs approved concurrently for the same requirement
    # both computed version = max()+1 — the constraint keeps the audit chain
    # sound (one approval 409s and rolls back) instead of writing two snapshots
    # with the same version.
    __table_args__ = (
        UniqueConstraint(
            "requirement_id", "version", name="uq_requirement_versions_req_version"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    requirement_id: Mapped[str] = mapped_column(
        ForeignKey("requirements.id", ondelete="CASCADE"), index=True, nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    change_request_id: Mapped[str | None] = mapped_column(String(36), nullable=True)

    code: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    category: Mapped[str] = mapped_column(String(24), nullable=False, default="functional")
    priority: Mapped[str] = mapped_column(String(4), nullable=False, default="P1")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="proposed")
    assumption: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

# Stage progression mirrors the core Solution Model journey (spec §3.1 / §4.2).
PROJECT_STAGES = [
    "discovery",
    "requirements",
    "clarification",
    "solution",
    "review",
    "poc",
    "delivery",
]

PROJECT_STATUSES = ["active", "archived"]


def _uuid() -> str:
    return str(uuid.uuid4())


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    customer: Mapped[str | None] = mapped_column(String(200), nullable=True)
    industry: Mapped[str | None] = mapped_column(String(100), nullable=True)
    background: Mapped[str | None] = mapped_column(Text, nullable=True)
    goals: Mapped[str | None] = mapped_column(Text, nullable=True)
    stage: Mapped[str] = mapped_column(String(32), nullable=False, default="discovery")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    # Sprint 19-C: provenance of template-instantiated projects (no FK — the
    # template may be deleted later; the diff endpoint handles a missing source)
    source_template_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # Sprint 20-D2: delivery branding — accent color used on covers, headers
    # and table headers of exported deliverables (hex like "#1F4E79"; None = default)
    brand_color: Mapped[str | None] = mapped_column(String(9), nullable=True)
    # Sprint 21: user system — ownership & tenant boundary (nullable so legacy
    # rows can be backfilled by the bootstrap script).
    owner_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL", name="fk_projects_owner_id_users"),
        nullable=True,
        index=True,
    )
    org_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("organizations.id", ondelete="SET NULL", name="fk_projects_org_id_organizations"),
        nullable=True,
        index=True,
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
    # RC4 consistency: monotonic project context clock.  It advances on
    # customer evidence / structured-fact mutations, including deletes.
    context_revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    context_updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    context_revisions: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict, server_default="{}"
    )

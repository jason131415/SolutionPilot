import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


class SolutionBlueprint(Base):
    """Solution Blueprint — one per project (spec §7)."""

    __tablename__ = "solution_blueprints"
    __table_args__ = (UniqueConstraint("project_id", name="uq_solution_blueprints_project"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    business_goal: Mapped[str | None] = mapped_column(Text, nullable=True)
    design_principles: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    solution_overview: Mapped[str | None] = mapped_column(Text, nullable=True)
    key_integrations: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    security_approach: Mapped[str | None] = mapped_column(Text, nullable=True)
    deployment_approach: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_approach: Mapped[str | None] = mapped_column(Text, nullable=True)
    key_assumptions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    open_decisions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # A01: human-edit protection — once true, regeneration never overwrites fields
    human_edited: Mapped[bool] = mapped_column(nullable=False, default=False, server_default="false")
    freshness_epoch: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # R2-SOL-02 (F-01): exact authoring-run identity. Written atomically with the
    # blueprint content by the Solution LLM success path, so attribution never
    # relies on "newest run at the same epoch". NULL only for historical rows /
    # non-LLM provenance, which fall back to the legacy epoch+recency path.
    source_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # B2-R4 / D-02: the generation attempt that produced this blueprint. This —
    # not `source_run_id`, not `freshness_epoch`, not a time window — is the
    # entry point for the completeness proof. NULL for historical rows and for
    # the legacy single-call path, which then fall back to the existing
    # manifest-derived status (never to FULL-by-inference).
    generation_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True, index=True
    )
    # "single" (legacy one call) | "grouped" (domain grouping + batches).
    generation_strategy: Mapped[str | None] = mapped_column(String(24), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

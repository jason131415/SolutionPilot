import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


class ProjectTemplate(Base):
    """Reusable project template — a snapshot of a finished project's solution
    knowledge (requirements / blueprint / components / AI design) that can be
    instantiated into a new project (Sprint 18 feature A: 经验复用).

    The snapshot stores plain copies (no FK references), so a template is
    immutable against later changes to the source project. Component
    requirement links are captured as requirement *titles* and re-mapped to
    freshly generated requirement ids at instantiation time.
    """

    __tablename__ = "project_templates"
    __table_args__ = (
        UniqueConstraint("group_key", "version", name="uq_project_templates_group_version"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # versioning (Sprint 19-A): same group_key = same template family,
    # version increments on each re-save; (group_key, version) is unique
    group_key: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    version: Mapped[int] = mapped_column(nullable=False, default=1)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    industry: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # source project this template was derived from (kept for provenance,
    # never used for live reads — snapshot is authoritative)
    source_project_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # Sprint 22 / workbuddy P1-1: ownership scoping so templates honour the
    # same data-isolation rules as projects. Kept nullable for legacy rows and
    # for templates whose source project has been deleted.
    owner_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", name="fk_templates_owner_id_users", ondelete="SET NULL"), index=True, nullable=True
    )
    org_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("organizations.id", name="fk_templates_org_id_organizations", ondelete="SET NULL"), index=True, nullable=True
    )
    # {
    #   "requirements": [{"title","category","priority","description","assumption"}],
    #   "blueprint": {business_goal, design_principles, solution_overview,
    #                 key_integrations, security_approach, deployment_approach,
    #                 ai_approach, key_assumptions, open_decisions},
    #   "components": [{"name","type","description","responsibility","technology",
    #                   "capabilities","purpose","requirement_titles"}],
    #   "ai_design": {capabilities, model_strategy, rag_strategy, agent_strategy,
    #                 tool_strategy, evaluation_strategy, safety_strategy, rationale}
    # }
    snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

# spec §8: at least answer these capability decisions
AI_CAPABILITIES = [
    "llm",
    "rag",
    "agent",
    "workflow",
    "fine_tuning",
    "tool",
    "mcp",
]


def _uuid() -> str:
    return str(uuid.uuid4())


class AIDesign(Base):
    """AI Architecture Design — kept separate from the app blueprint (spec §8)."""

    __tablename__ = "ai_designs"
    __table_args__ = (UniqueConstraint("project_id", name="uq_ai_designs_project"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    # capability decisions (subset of AI_CAPABILITIES that apply)
    capabilities: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    model_strategy: Mapped[str | None] = mapped_column(Text, nullable=True)
    rag_strategy: Mapped[str | None] = mapped_column(Text, nullable=True)
    agent_strategy: Mapped[str | None] = mapped_column(Text, nullable=True)
    tool_strategy: Mapped[str | None] = mapped_column(Text, nullable=True)
    evaluation_strategy: Mapped[str | None] = mapped_column(Text, nullable=True)
    safety_strategy: Mapped[str | None] = mapped_column(Text, nullable=True)
    # decision rationale tied to requirements (spec §23: why this decision)
    rationale: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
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

    @property
    def applicable(self) -> bool:
        """RC4-B1 P0-Q1 — is a project-level AI design required at all?

        Read-time projection, no column and therefore no migration. The
        invariant is enforced where the design is generated
        (`app.services.ai_design`): an N/A design carries **no** capability
        decisions and an applicable design always carries at least one, so
        "has capabilities" *is* "AI applies to this project".

        This is what makes the decision explainable (P0-Q1 §4): `applicable`
        answers yes/no, `rationale[0]` carries the reason, and the strategy
        fields state 不适用 instead of silently holding template text.
        """
        return bool(self.capabilities)


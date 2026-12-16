from datetime import datetime
from uuid import uuid4

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

AGENT_RUN_STATUSES = ["success", "fallback", "failed", "running", "aborted"]


def _uuid() -> str:
    return str(uuid4())


class AgentRun(Base):
    """Agent execution audit trail (spec §12.1): used for audit, debug, prompt evaluation, cost."""

    __tablename__ = "agent_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    agent_name: Mapped[str] = mapped_column(String(40), index=True)
    task: Mapped[str] = mapped_column(String(300))
    input_context: Mapped[str] = mapped_column(Text, default="")
    output: Mapped[str] = mapped_column(Text, default="")
    # B2-02 (RC4 Exit Review P1-01): `model` is the LEGACY compatibility field.
    # Historically it mixed two semantics — BaseAgent wrote the *requested*
    # model while DocumentAgent's success path wrote the provider-returned
    # model — so old rows are not trustworthy for attribution. For newly
    # created LLM runs it mirrors `requested_model`; fallback runs (no
    # provider request) keep "". Consumers requiring audit-grade attribution
    # must use `requested_model` / `actual_model`.
    model: Mapped[str] = mapped_column(String(100), default="")
    # The model name this product sent in the provider request payload. Only
    # set when a real LLM provider request was made (never for fallback /
    # rule-engine runs). NULL for historical rows (not backfilled — their
    # legacy `model` semantics are mixed and cannot be recovered).
    requested_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # The model name the provider actually returned in the response body /
    # stream. Strictly provider-observed: NULL when the provider returned no
    # model field, when no provider request was made, or for historical rows.
    # Never falls back to `requested_model`.
    actual_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    prompt_version: Mapped[str] = mapped_column(String(60), default="")
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(16), default="running")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

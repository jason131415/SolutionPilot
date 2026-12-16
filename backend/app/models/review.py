import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

REVIEW_STATUSES = ["open", "acknowledged"]
FINDING_SEVERITIES = ["high", "medium", "low"]
# B2-R4 / D-05: what actually produced this review. Presenting a partially
# recovered or fully deterministic review as a complete LLM review is a
# correctness failure, so the value must be recorded, not inferred.
REVIEW_TYPES = ["llm", "llm_partial", "deterministic_fallback"]
# How much the recorded scores can be trusted:
#   original_with_caveat — the LLM scores stand, but some findings were
#                          rejected (or references were repaired); the score
#                          does not cover the rejected ones.
#   adjusted             — the score was recomputed from the surviving findings.
#   fallback             — no LLM scores at all; deterministic engine output.
SCORE_BASES = ["original_with_caveat", "adjusted", "fallback"]


def _uuid() -> str:
    return str(uuid.uuid4())


class Review(Base):
    """Solution Reviewer output — independent of the Solution Architect (spec §10)."""

    __tablename__ = "reviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    overall_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # {"requirement_coverage": int, "security": int, "delivery_feasibility": int}
    scores: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # [{"severity", "title", "description", "recommendation"}]
    findings: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    freshness_epoch: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # B2-R4 / D-05: provenance of THIS review row. NULL means "predates the
    # field" — consumers must then present it with no LLM claim at all.
    review_type: Mapped[str | None] = mapped_column(String(24), nullable=True)
    score_basis: Mapped[str | None] = mapped_column(String(24), nullable=True)
    # {
    #   "raw_output_id": str,          -> review_raw_outputs.id (IC-04)
    #   "recovered": [ {index, from, to} ],
    #   "rejected":  [ {index, reason} ],
    #   "blocking_rejected": [index],
    #   "blocking_fail_closed": bool,
    #   "counts": {"llm": int, "recovered": int, "rejected": int}
    # }
    review_recovery: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
